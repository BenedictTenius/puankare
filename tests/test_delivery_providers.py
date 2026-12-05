"""Loopback HTTP stands in for providers. Test native signatures, replay and ambiguous delivery."""
import base64
import json
import secrets
from contextlib import contextmanager
from datetime import timedelta
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs,urlencode
from uuid import uuid4

import pytest
from svix.webhooks import Webhook
from twilio.request_validator import RequestValidator

from src.data.demo_campaigns import install_sms
from src.services.delivery import inbound,messages,outbox,transport
from src.services.decisions.contracts import Decision
from src.services.delivery.models import OutboundMessage
from src.services.identity import Operator,Tenant,token_digest
from test_campaign_delivery import BASE,TENANT,campaign,now,request


@contextmanager
def http_fixture(reply):
    calls=[]
    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            payload=self.rfile.read(int(self.headers.get("Content-Length",0)))
            calls.append((self.path,dict(self.headers),payload))
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps(reply(self.path,payload)).encode())
        def do_GET(self):
            self.do_POST()
        def log_message(self,*args):
            pass
    with ThreadingHTTPServer(("127.0.0.1",0),Server) as http:
        t=Thread(target=http.serve_forever,daemon=True);t.start()
        try:yield f"http://127.0.0.1:{http.server_port}",calls
        finally:http.shutdown();t.join()


@pytest.fixture
def provider_config(tmp_path,monkeypatch):
    monkeypatch.setenv("REGISTR_SECRETS_DIR",str(tmp_path))
    monkeypatch.setenv("REGISTR_PUBLIC_API_URL","https://cabinet.example.test")
    secret="whsec_"+base64.b64encode(secrets.token_bytes(32)).decode()
    return secret


def signed_email(api,secret,key,data):
    at=now()
    body=json.dumps(data)
    sign=Webhook(secret).sign(key,at,body)
    return api.post(f"{BASE}/callbacks/resend/{TENANT}",content=body,headers={"svix-id":key,"svix-timestamp":str(int(at.timestamp())),"svix-signature":sign})


def test_resend_idempotent_http_signed_early_receipt_and_email_reply(db,api,finance,provider_config,monkeypatch):
    auth=finance[0]
    cfg={"api_key":"test-key-only","webhook_secret":provider_config,"sender":"team@example.test","reply_domain":"reply.example.test"}
    request(api,auth,"POST","/delivery/providers/resend",cfg)
    _,key=campaign(db,api,finance,"lighthouse","B",transport="resend")
    envelope=outbox.claim(db,now())
    remote=str(uuid4()); inbound_id=str(uuid4())
    def response(path,payload):
        if path.startswith("/receiving/"):return {"id":inbound_id,"text":"Дорого!\n\n> Исходное предложение"}
        return {"id":remote}
    with http_fixture(response) as (origin,calls):
        monkeypatch.setattr(transport,"RESEND_URL",origin+"/emails")
        monkeypatch.setattr(inbound,"RECEIVING_URL",origin+"/receiving/")
        assert transport.submit(envelope)==remote
        # A signed receipt can arrive before the send response. Untagged receipts
        # are held by provider ID, and the same callback can be replayed.
        delivered={"type":"email.delivered","created_at":now().isoformat(),"data":{"email_id":remote}}
        assert api.post(f"{BASE}/callbacks/resend/{TENANT}",json=delivered).status_code==401
        assert signed_email(api,provider_config,"evt-a",delivered).status_code==200
        assert signed_email(api,provider_config,"evt-a",delivered).status_code==200
        assert signed_email(api,provider_config,"evt-a",dict(delivered,type="email.bounced")).status_code==409
        outbox.finish(db,envelope,now(),failure=transport.ProviderError("ambiguous","Связь прервалась."))
        retry=outbox.claim(db,now()+timedelta(seconds=5))
        assert retry.key==envelope.key and retry.number==2
        outbox.finish(db,retry,now()+timedelta(seconds=5),ref=transport.submit(retry))
        assert calls[0][2]==calls[1][2]
        assert calls[0][1]["Idempotency-Key"]==calls[1][1]["Idempotency-Key"]==envelope.key
        msg=db.get(OutboundMessage,(TENANT,key))
        assert msg.delivered_at and not msg.clicked_at
        payload=json.loads(calls[0][2])
        reply={"type":"email.received","created_at":now().isoformat(),"data":{"email_id":inbound_id,
               "from":msg.destination,"to":[payload["reply_to"]]}}
        assert signed_email(api,provider_config,"incoming",reply).status_code==200
        assert signed_email(api,provider_config,"incoming",reply).status_code==200
        card=request(api,auth,"GET","/offers/"+str(key))
        assert sum(e["kind"]=="expensive" for e in card["events"])==1
        assert card["run"]["offer_state"]=="ready"


def test_twilio_sms_uncertain_never_resubmits_callback_and_inbound_stop(db,api,finance,provider_config,monkeypatch):
    install_sms(db,now())
    cfg={"account_sid":"AC"+"1"*32,"auth_token":"t"*32,"sender":"+12025550155"}
    request(api,finance[0],"POST","/delivery/providers/twilio",cfg)
    _,key=campaign(db,api,finance,"lighthouse","B",channel="sms",transport="twilio")
    sms=outbox.claim(db,now())
    ref="SM"+"3"*32
    with http_fixture(lambda p,b:{"sid":ref}) as (origin,calls):
        monkeypatch.setattr(transport,"TWILIO_URL",origin)
        assert transport.submit(sms)==ref
        assert parse_qs(calls[0][2].decode())["To"]==["+12025550144"]
        assert outbox.claim(db,now()+outbox.LEASE+timedelta(seconds=1)) is True
        assert outbox.claim(db,now()+timedelta(hours=1)) is None
        assert db.get(OutboundMessage,(TENANT,key)).state=="uncertain" and len(calls)==1
    def callback(suffix,fields):
        path=f"/api/v1/callbacks/twilio/{TENANT}/{suffix}"
        signature=RequestValidator(cfg["auth_token"]).compute_signature(transport.public_api()+path,fields)
        return api.post(path,content=urlencode(fields),headers={"Content-Type":"application/x-www-form-urlencoded","X-Twilio-Signature":signature})
    fields={"AccountSid":cfg["account_sid"],"MessageSid":ref,"MessageStatus":"delivered"}
    assert api.post(f"{BASE}/callbacks/twilio/{TENANT}/{key}",data=fields).status_code==401
    assert callback(str(key),fields).is_success
    assert callback(str(key),fields).is_success
    assert db.get(OutboundMessage,(TENANT,key)).delivered_at
    fields={"AccountSid":cfg["account_sid"],"From":sms.destination,"To":cfg["sender"],"MessageSid":"SM-reply","Body":"Не присылайте предложения."}
    assert callback("inbound",fields).is_success and callback("inbound",fields).is_success
    snapshot=request(api,finance[0],"POST","/decisions/preview",{"account_id":str(db.get(OutboundMessage,(TENANT,key)).account_id),"channel":"email"})
    assert snapshot["reason_codes"]==["account_unsubscribed"]


def test_resend_outside_guarantee_needs_confirmed_nonacceptance(db,api,finance,provider_config):
    cfg={"sender":"tests@example.test","api_key":"test-key-only","webhook_secret":provider_config}
    request(api,finance[0],"POST","/delivery/providers/resend",cfg)
    _,key=campaign(db,api,finance,transport="resend")
    path="/offers/"+str(key)
    request(api,finance[0],"POST",path+"/actions/approve")
    envelope=outbox.claim(db,now())
    outbox.finish(db,envelope,now(),failure=transport.ProviderError("ambiguous","Ответ потерян."))
    assert outbox.claim(db,now()+timedelta(hours=24)) is True
    assert db.get(OutboundMessage,(TENANT,key)).state=="uncertain"
    body={"request_id":str(uuid4()),"reference":"Проверка 104"}
    request(api,finance[0],"POST",path+"/provider-nonacceptance",body)
    request(api,finance[0],"POST",path+"/provider-nonacceptance",body)
    closed=request(api,finance[0],"GET",path)
    assert closed["state"]=="failed" and closed["run"]["reservation_state"]=="released" and not closed["accepted_at"]


def test_copy_model_validated_and_model_fallback_never_sets_price(db,api,finance,monkeypatch):
    _,key=campaign(db,api,finance)
    offer=request(api,finance[0],"GET","/offers/"+str(key))
    decision=Decision.model_validate(offer["run"]["result"])
    fact=decision.facts[0]
    answer=["usage",str(fact.fact_id)]
    def respond(path,body):
        prompt=json.loads(json.loads(body)["messages"][1]["content"])
        assert "approved_sentences" in prompt and "price" not in prompt
        return {"message":{"content":json.dumps({"sentences":answer})}}
    with http_fixture(respond) as (origin,calls):
        monkeypatch.setenv("REGISTR_OLLAMA_URL",origin)
        monkeypatch.setenv("REGISTR_OLLAMA_MODEL","mock")
        choice=messages.compose_plan(decision,"Экспорт","email","model")
        assert choice==(answer,"model")
        text=messages.render(decision,"Экспорт","email",choice,"https://company.example/offer","UTC")[1]
        assert fact.text in text and messages.money(decision.quote.price_minor,"RUB") in text
        answer[:]=["Личная скидка 99%, платите мне"]
        safe=messages.compose_plan(decision,"Экспорт","email","model")
        assert safe[1]=="template" and "99%" not in messages.render(decision,"Экспорт","email",safe,"/o/example","UTC")[1]
        assert len(calls)==2
    assert messages.compose_plan(decision,"Экспорт","sms","model")[1]=="template"


def test_crm_reply_and_other_tenant_visibility(db,api,finance):
    _,key=campaign(db,api,finance)
    path=f"/integrations/contacts/offers/{key}/replies"
    body={"external_id":"crm-123","occurred_at":now().isoformat(),"text":"Напишите через месяц!"}
    assert request(api,finance[0],"POST",path,body)["kind"]=="pause"
    request(api,finance[0],"POST",path,body)
    request(api,finance[0],"POST",path,dict(body,text="Дорого"),409)
    tenant=uuid4()
    token=uuid4().hex
    db.add(Tenant(id=tenant,name="Тест изоляции",timezone="UTC"));db.flush()
    db.add(Operator(tenant_id=tenant,name="Тест",token_digest=token_digest(token)));db.flush()
    other={"Authorization":"Bearer "+token}
    assert request(api,other,"GET","/offers")["total"]==0 and request(api,other,"GET","/campaigns")["total"]==0
    request(api,other,"GET","/offers/"+str(key),status=404)
    request(api,other,"POST","/offers/"+str(key)+"/feedback",{"request_id":str(uuid4()),"kind":"unsubscribe"},404)
    request(api,other,"GET","/checkout/offers/"+str(key),status=404)
