"""Verbindung zu Home Assistant ueber die Supervisor-API (Websocket + REST)."""
import asyncio
import json
import logging
import os
import time

import aiohttp

log = logging.getLogger("einkauf.ha")


def _read_s6_env(name):
    """s6-overlay v3 legt die Container-Umgebung als Dateien ab."""
    for d in ("/run/s6/container_environment", "/var/run/s6/container_environment"):
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                return f.read().strip() or None
        except OSError:
            continue
    return None


class HA:
    def __init__(self, on_event):
        self.token = os.environ.get("SUPERVISOR_TOKEN") or _read_s6_env("SUPERVISOR_TOKEN")
        self.ws_url = os.environ.get("HA_WS_URL", "ws://supervisor/core/websocket")
        self.rest_url = os.environ.get("HA_REST_URL", "http://supervisor/core/api")
        self.enabled = bool(self.token)
        self.on_event = on_event
        self.states = {}
        self.services = {}
        self.session = None
        self.ws = None
        self._id = 0
        self._pending = {}
        self.connected = asyncio.Event()
        self._event_lock = asyncio.Lock()

    # ---------------------------------------------------------------- low level
    async def start(self):
        if not self.enabled:
            log.warning("Kein SUPERVISOR_TOKEN – laufe ohne Home Assistant (Testmodus)")
            return
        self.session = aiohttp.ClientSession()
        asyncio.create_task(self._loop())

    async def _loop(self):
        while True:
            try:
                await self._connect()
            except Exception as e:  # noqa: BLE001
                log.warning("HA-Verbindung getrennt: %s", e)
            self.connected.clear()
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("getrennt"))
            self._pending.clear()
            await asyncio.sleep(10)

    async def _connect(self):
        async with self.session.ws_connect(self.ws_url, heartbeat=30, max_msg_size=0) as ws:
            self.ws = ws
            msg = await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": self.token})
            msg = await ws.receive_json()
            if msg.get("type") != "auth_ok":
                raise ConnectionError(f"Auth fehlgeschlagen: {msg}")
            log.info("Mit Home Assistant verbunden")
            reader = asyncio.create_task(self._reader(ws))
            try:
                for ev in ("state_changed", "tag_scanned", "einkauf_add"):
                    await self.call({"type": "subscribe_events", "event_type": ev})
                await self.refresh()
                self.connected.set()
                asyncio.create_task(self._dispatch("connected", {}))
                await reader
            finally:
                reader.cancel()

    async def _reader(self, ws):
        async for m in ws:
            if m.type != aiohttp.WSMsgType.TEXT:
                break
            msg = json.loads(m.data)
            if msg.get("type") == "result":
                fut = self._pending.pop(msg["id"], None)
                if fut and not fut.done():
                    if msg.get("success"):
                        fut.set_result(msg.get("result"))
                    else:
                        fut.set_exception(RuntimeError(str(msg.get("error"))))
            elif msg.get("type") == "event":
                ev = msg["event"]
                et = ev["event_type"]
                data = ev.get("data", {})
                if et == "state_changed":
                    ns = data.get("new_state")
                    if ns:
                        self.states[data["entity_id"]] = ns
                    else:
                        self.states.pop(data["entity_id"], None)
                # Eigene Task: der Handler darf selbst wieder HA aufrufen, ohne den Leser zu blockieren
                asyncio.create_task(self._dispatch(et, data))

    async def _dispatch(self, et, data):
        async with self._event_lock:          # Ereignisse in Reihenfolge abarbeiten
            try:
                await self.on_event(et, data)
            except Exception:  # noqa: BLE001
                log.exception("Fehler bei Ereignis %s", et)

    async def call(self, payload, timeout=20):
        if not self.ws or self.ws.closed:
            raise ConnectionError("nicht verbunden")
        self._id += 1
        payload = dict(payload, id=self._id)
        fut = asyncio.get_running_loop().create_future()
        self._pending[self._id] = fut
        await self.ws.send_json(payload)
        return await asyncio.wait_for(fut, timeout)

    # ---------------------------------------------------------------- helpers
    async def refresh(self):
        try:
            cfg = await self.call({"type": "get_config"})
            tz = cfg.get("time_zone")
            if tz and os.environ.get("TZ") != tz:
                os.environ["TZ"] = tz
                time.tzset()
                log.info("Zeitzone: %s", tz)
        except Exception as e:  # noqa: BLE001
            log.warning("Zeitzone nicht ermittelt: %s", e)
        states = await self.call({"type": "get_states"})
        self.states = {s["entity_id"]: s for s in states}
        self.services = await self.call({"type": "get_services"})

    async def service(self, domain, service, data=None, target=None, response=False):
        if not self.enabled or not self.connected.is_set():
            log.debug("Nicht verbunden, uebersprungen: %s.%s %s", domain, service, data)
            return None
        p = {"type": "call_service", "domain": domain, "service": service, "service_data": data or {}}
        if target:
            p["target"] = target
        if response:
            p["return_response"] = True
        return await self.call(p)

    async def notify(self, service, title, message, url=None, tag=None, timeout=None, actions=None):
        if not service:
            return
        data = {"channel": "Einkaufsliste", "importance": "high"}
        if url:
            data["clickAction"] = url
            data["url"] = url
        if tag:
            data["tag"] = tag
        if timeout:
            data["timeout"] = timeout
        if actions:
            data["actions"] = actions
        try:
            await self.service("notify", service, {"title": title, "message": message, "data": data})
        except Exception as e:  # noqa: BLE001
            log.warning("Benachrichtigung an %s fehlgeschlagen: %s", service, e)

    async def clear_notification(self, service, tag):
        try:
            await self.service("notify", service, {"message": "clear_notification", "data": {"tag": tag}})
        except Exception:  # noqa: BLE001
            pass

    async def set_state(self, entity_id, state, attributes):
        if not self.enabled:
            return
        try:
            async with self.session.post(f"{self.rest_url}/states/{entity_id}",
                                         headers={"Authorization": f"Bearer {self.token}"},
                                         json={"state": state, "attributes": attributes}) as r:
                if r.status >= 300:
                    log.warning("Status %s fuer %s: %s", r.status, entity_id, await r.text())
        except Exception as e:  # noqa: BLE001
            log.warning("set_state %s: %s", entity_id, e)

    async def todo_items(self, entity_id):
        res = await self.service("todo", "get_items", {"status": "needs_action"},
                                 target={"entity_id": entity_id}, response=True)
        if not res:
            return []
        resp = res.get("response", {}).get(entity_id, {})
        return resp.get("items", [])

    async def todo_remove(self, entity_id, uids):
        if uids:
            await self.service("todo", "remove_item", {"item": uids}, target={"entity_id": entity_id})

    async def supervisor_self(self):
        if not self.enabled:
            return {}
        try:
            async with self.session.get(os.environ.get("SUPERVISOR_URL", "http://supervisor") + "/addons/self/info",
                                        headers={"Authorization": f"Bearer {self.token}"}) as r:
                return (await r.json()).get("data", {})
        except Exception as e:  # noqa: BLE001
            log.warning("Supervisor-Info: %s", e)
            return {}

    async def panel_url(self, slug):
        try:
            panels = await self.call({"type": "get_panels"})
        except Exception:  # noqa: BLE001
            return None
        for path, p in (panels or {}).items():
            cfg = p.get("config") or {}
            if cfg.get("ingress") == slug:
                return "/" + path
        return None

    async def device_name(self, device_id):
        try:
            devs = await self.call({"type": "config/device_registry/list"})
        except Exception:  # noqa: BLE001
            return None
        for d in devs or []:
            if d.get("id") == device_id:
                return d.get("name_by_user") or d.get("name")
        return None
