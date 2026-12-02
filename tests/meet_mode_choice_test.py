#!/usr/bin/env python3
"""Exercise real link choice state and menu; no Telegram or worker network."""
import ast
import asyncio
import importlib.util
import re
import secrets
import time
from pathlib import Path
from typing import Any
root = Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("i18n",root/"app/i18n.py")
lang=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lang)
source=(root/"app/main.py").read_text()
tree=ast.parse(source)
names={"telegram_reply_keyboard","create_meet_choice","consume_meet_choice","send_meet_choice","normalize_meet_url"}
nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names]
messages=[]
async def save_state(): pass
async def tg_text(*args,**kwargs): messages.append((args,kwargs))
env=dict(Any=Any,MEET_CHOICE_TTL_SECONDS=1800,secrets=secrets,time=time,state={},re=re,
         MEET_RE=re.compile(r"https://meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}"), 
         i18n_menu=lang.menu,user_language=lambda _: "fa",ADMINUSER="",save_state=save_state,tg_text=tg_text,
         t=lambda _,key,**kw:lang.tr("fa",key,**kw))
exec(compile(ast.Module(body=nodes,type_ignores=[]),"main.py","exec"),env)
menu=env["telegram_reply_keyboard"]("42")
assert lang.menu("fa")["now"] not in [b["text"] for r in menu["keyboard"] for b in r]
for language in lang.SUPPORTED_LANGUAGES:
    assert "now" not in lang.profile(language)["commands"]
    assert lang.BUTTON_ACTIONS[lang.menu(language)["now"]]=="/now"
    assert lang.tr(language,"choose_now") and lang.tr(language,"choose_calendar")
link="https://meet.google.com/abc-defg-hij"
asyncio.run(env["send_meet_choice"]("42",link))
buttons=messages[0][1]["reply_markup"]["inline_keyboard"]
assert len(buttons)==2
now=buttons[0][0]["callback_data"]
assert len(now.encode())<=64
consume=env["consume_meet_choice"]
assert consume("99",now) is None
assert consume("42",now)==("now",link)
assert consume("42",now) is None
old=env["create_meet_choice"]("42",link)
new=env["create_meet_choice"]("42",link)
assert consume("42","meet:calendar:"+old) is None
assert consume("42","meet:calendar:"+new)==("calendar",link)
expired=env["create_meet_choice"]("42",link)
env["state"]["pending_meet_choices"]["42"]["expires"]=time.time()-1
assert consume("42","meet:now:"+expired) is None
assert 'await send_meet_choice(chat_id, meet_url)\n                            continue' in source
assert source.index("await send_meet_choice(chat_id, meet_url)")<source.index("record_request,\n                        str(chat_id)")
print("MEET_MODE_CHOICE_PASS")
