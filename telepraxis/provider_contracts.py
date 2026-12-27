"""Reviewed wire mappings for injected transports or a separately approved sandbox.

There is deliberately no public route from the synthetic web app to these clients.
The SQL shadow holds only opaque keys, state and timestamps. It never authorizes
a clinical transition. Provider URLs, notes and participant tokens stay out of it.
"""
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlencode, urlsplit, parse_qs
from uuid import UUID

from integration_runtime import (ConfigurationError, IntegrationRuntimeError,
    ProviderResponseError, idempotency_key, meetone_room_contract, validate_json_payload)


def require(ok):
    if not ok:
        raise IntegrationRuntimeError("Provider contract mismatch")


def identifier(value):
    try:
        require(isinstance(value, str) and str(UUID(value)) == value.lower())
    except ValueError as exc:
        raise IntegrationRuntimeError("Invalid resource identifier") from exc
    return value.lower()


def instant(value):
    require(isinstance(value, str) and 10 < len(value) < 48)
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        require(stamp.tzinfo is not None)
        return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as exc:
        raise IntegrationRuntimeError("Invalid provider time") from exc


def meeting_event(event):
    """Allowlist the room state only. Tokens also occur in nested participants."""
    validate_json_payload(event, required=("event", "occurred_at", "payload"))
    kind = event["event"]
    states = {"room.created": "active", "room.reopened": "active",
              "room.closed": "closed", "room.deleted": "deleted"}
    require(isinstance(kind, str) and kind in states)
    payload = validate_json_payload(event["payload"], required=("public_id",))
    return dict(id=identifier(payload["public_id"]), status=states[kind],
                updated=instant(event["occurred_at"]))


def appointment_hint(event):
    """A scheduling webhook is only a hint. Fetch the authoritative record."""
    validate_json_payload(event, required=("event", "occurred_at", "payload"))
    require(event["event"] in ("appointment.created","appointment.cancel","appointment.complete",
                                "appointment.schedule","appointment.reschedule","appointment.reopen"))
    data = validate_json_payload(event["payload"],required=("public_id",))
    return dict(id=identifier(data["public_id"]),occurred=instant(event["occurred_at"]))


def appointment(item):
    validate_json_payload(item, required=("id", "status", "updated_at", "scheduled_at"))
    status = item["status"]
    require(status in ("requested", "unconfirmed", "confirmed", "completed", "cancelled"))
    scheduled = item["scheduled_at"]
    require(scheduled is not None or status in ("requested", "cancelled"))
    return dict(id=identifier(item["id"]), status=status, updated=instant(item["updated_at"]),
                scheduled=instant(scheduled) if scheduled is not None else None)


def init_shadow(db):
    db.execute("""create table if not exists provider_shadow(
        scope text, kind text, external_id text, updated text, body text,
        primary key(scope, kind, external_id))""")
    db.execute("""create table if not exists provider_watermarks(
        scope text, kind text, updated text, primary key(scope,kind))""")


def merge_shadow(db, scope, kind, row):
    body = json.dumps(row, sort_keys=True, separators=(",", ":"))
    old = db.execute("select updated,body from provider_shadow where scope=? and kind=? and external_id=?",
                     (scope, kind, row["id"])).fetchone()
    if old and old[0] >= row["updated"]:
        if old[0] == row["updated"] and old[1] != body:
            raise IntegrationRuntimeError("Conflicting provider versions require reconciliation")
        return False
    db.execute("insert or replace into provider_shadow values (?,?,?,?,?)",
               (scope, kind, row["id"], row["updated"], body))
    return True


class MeetOne:
    """Organization token for a single tenant and practice. No instance token."""
    route = "/api/v1/appointments"

    def __init__(self, client, practice):
        config = client.config
        if (not practice or config.key != "meetone" or not config.tenant or
                (config.base_url or "").rstrip("/") != f"https://{config.tenant}.meetone.io"):
            raise ConfigurationError("Invalid tenant binding")
        self.client = client
        self.scope = idempotency_key("meetone",config.environment + ":" + config.tenant,practice)

    def room(self, public_id):
        key = identifier(public_id)
        result = meetone_room_contract(self.client.request("GET", "/api/rooms/"+key, operation="room.read"))
        require(identifier(result["public_id"]) == key)
        return result

    def lookup(self, external_id):
        result = self.client.request("GET", "/api/rooms?"+urlencode({"external_id":external_id}),
                                     operation="room.lookup")
        validate_json_payload(result, required=("rooms",))
        rows = result["rooms"]
        require(isinstance(rows,list) and len(rows)<=1)
        if not rows:
            return None
        validate_json_payload(rows[0], required=("external_id",))
        require(rows[0]["external_id"] == external_id)
        item = meetone_room_contract(rows[0])
        identifier(item["public_id"])
        return item

    def ensure_room(self, visit_id, scheduled_at):
        require(isinstance(visit_id,str) and visit_id.strip())
        key = idempotency_key("meetone", self.scope, visit_id)
        payload = {"name":"Telepraxis", "scheduled_at":instant(scheduled_at), "external_id":key}
        existing = self.lookup(key)
        if existing:
            return existing
        try:
            # The documented unique external_id is authoritative. A timeout is
            # reconciled by lookup, never by blindly repeating a create.
            raw = self.client.request("POST","/api/rooms",payload,idempotency=key,
                                      operation="room.create",retry_write=False)
            result = meetone_room_contract(raw)
            require(raw.get("external_id")==key)
            identifier(result["public_id"])
            return result
        except ProviderResponseError as error:
            if error.status==400 or error.retryable:
                confirmed = self.lookup(key)
                if confirmed:
                    return confirmed
            raise

    def close_room(self, public_id):
        key = identifier(public_id)
        self.client.request("PUT","/api/rooms/"+key+"/close",operation="room.close",retry_write=False)
        return self.room(key)

    def read_appointment(self, public_id):
        key=identifier(public_id)
        row=appointment(self.client.request("GET",self.route+"/"+key,operation="appointment.read"))
        require(row["id"]==key)
        return row

    def _next(self, header, since):
        if not header:
            return None
        links = re.findall(r'<([^>]+)>\s*;\s*rel\s*=\s*"?next\b',header,re.I)
        if not links:
            require(not re.search(r'rel\s*=\s*"?next\b', header, re.I))
            return None
        require(len(links)==1 and len(links[0])<=4096)
        url = urlsplit(links[0])
        origin = urlsplit(self.client.config.base_url)
        require(url.scheme=="https" and url.netloc==origin.netloc and
                url.path==self.route and not url.fragment)
        try:
            query = parse_qs(url.query, strict_parsing=True, max_num_fields=3)
        except ValueError as exc:
            raise IntegrationRuntimeError("Malformed sync link") from exc
        require(set(query)<= {"page","per_page","updated_since"} and
                query.get("updated_since")==[since] and len(query.get("page",[]))==1)
        return url.path+"?"+url.query

    def sync(self, db, since, max_pages=50):
        init_shadow(db)
        kind = "appointment"
        scope = self.scope
        old = db.execute("select updated from provider_watermarks where scope=? and kind=?",
                         (scope,kind)).fetchone()
        since = old[0] if old else instant(since)
        path = self.route+"?"+urlencode({"updated_since":since,"per_page":100})
        visited, rows = set(), []
        while path:
            require(path not in visited and len(visited)<max_pages)
            visited.add(path)
            body,headers=self.client.request("GET",path,operation="appointment.sync",include_headers=True)
            validate_json_payload(body, required=("data",),max_bytes=1_048_576)
            require(type(body["data"]) is list and len(body["data"])<=100)
            rows.extend(appointment(item) for item in body["data"])
            path=self._next(headers.get("link"),since)
        # Keep network requests outside the write transaction. Commit the
        # watermark only with the entire batch. Repeat the boundary timestamp.
        db.execute("savepoint sync_batch")
        try:
            changed=sum(merge_shadow(db,scope,kind,row) for row in rows)
            high=max([since]+[r["updated"] for r in rows])
            db.execute("""insert into provider_watermarks values (?,?,?)
                on conflict(scope,kind) do update set updated=max(updated,excluded.updated)""",
                (scope,kind,high))
        except Exception:
            db.execute("rollback to sync_batch")
            raise
        finally:
            db.execute("release sync_batch")
        return dict(pages=len(visited),received=len(rows),changed=changed,watermark=high)


def fhir_capabilities(client):
    """Read R4 server capabilities. No patient read or write is inferred."""
    require(client.config.key=="fhir")
    result = client.request("GET","/metadata",operation="fhir.metadata")
    validate_json_payload(result,required=("resourceType","fhirVersion","rest"),max_bytes=1_048_576)
    require(result["resourceType"]=="CapabilityStatement" and result["fhirVersion"]=="4.0.1")
    require(isinstance(result["rest"],list))
    methods={}
    for rest in result["rest"]:
        validate_json_payload(rest,required=("mode",),max_bytes=1_048_576)
        if rest["mode"]!="server":continue
        for resource in rest.get("resource",[]):
            validate_json_payload(resource,required=("type",))
            if resource["type"] not in ("Patient","Encounter","DocumentReference","Appointment"):continue
            codes=set()
            for item in resource.get("interaction",[]):
                validate_json_payload(item,required=("code",))
                require(type(item["code"]) is str)
                if item["code"] in ("read","search-type","create","update"):codes.add(item["code"])
            methods[resource["type"]]=sorted(codes)
    return methods


def validate_fcm(client, project, registration_token, *, consent):
    """FCM v1 validation only. The message has no patient or appointment data."""
    require(client.config.key=="fcm" and client.config.tenant==project and
            client.config.base_url.rstrip("/")=="https://fcm.googleapis.com")
    require(consent is True and re.fullmatch(r"[a-z0-9-]{1,63}",project))
    require(isinstance(registration_token,str) and 1<=len(registration_token)<=4096)
    body={"validate_only":True,"message":{"token":registration_token,
          "notification":{"title":"Telepraxis","body":"Bitte öffnen Sie die App."}}}
    response=client.request("POST",f"/v1/projects/{project}/messages:send",body,
                            operation="notification.validate",retry_write=False,
                            idempotency=idempotency_key("fcm","validate",registration_token))
    require(isinstance(response,dict))
    return {"validated":True,"delivered":False}
