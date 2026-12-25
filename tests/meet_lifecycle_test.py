"""Run deployed wait code with deterministic browser events and a fake clock."""
import json
import subprocess
import sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/"patches"),str(root/"scripts")]
from patch_meet_lifecycle import HOOK, WAIT, patch, verify_scope
from worker_auth_monitor import can_recover, chrome_name

try:
    patch(b"drift")
except ValueError:
    pass
else:
    raise AssertionError("unexpected worker revision accepted")
assert chrome_name(9126) == "beonmeet-chrome-single"
assert chrome_name(9133) == "beonmeet-isolated-chrome-3"
row = dict(reason="probe_timeout",running_jobs=0,failures=3,last_restart=0,restart_streak=0)
assert can_recover(row,5000)
for change in [dict(running_jobs=1),dict(last_restart=4900),dict(failures=2),dict(restart_streak=2),
               dict(reason="google_security_challenge")]:
    assert not can_recover(dict(row,**change),5000)
js = """
'use strict';
const assert=require('node:assert/strict'), {EventEmitter}=require('events');
async function run(kind){
 const url='https://meet.google.com/abc-defg-hij', userId='test',eventId='only',botId='only';
 const events=[], page=new EventEmitter();
 let tick, deadline, joinedMeeting=false, beOnMeetAdmissionNotified=false;
 const fetch=async (_,opt)=>{events.push(JSON.parse(opt.body).stage);return {ok:true}};
 const setInterval=f=>{tick=f;queueMicrotask(async()=>{
   if(kind==='crash')page.emit('crash');
   else if(kind==='closed')page.emit('close');
   else {await tick();if(deadline)deadline()}
 });return 1};
 const setTimeout=f=>{deadline=f;return 2},clearInterval=()=>{},clearTimeout=()=>{deadline=null};
 const notifyBeOnMeetWaitingForAdmission=async()=>events.push('pending');
 const wanderingTime=600000,error_1={WaitingAtLobbyRetryError:Error};
 page.goto=async()=>{};page.url=()=>url;page.isClosed=()=>false;
 global.location=new URL(url);global.getComputedStyle=()=>({visibility:'visible'});
 const labels=kind==='alone'?['Leave call']:['Leave call','Microphone','People - 2 joined'];
 global.document={body:{innerText:kind==='waiting'?'Asking to join':kind==='deny'?"You can't join this meeting":''},
 querySelectorAll:q=>q==='[data-avatar-count]'?[]:labels.map(x=>({getClientRects:()=>[1],getAttribute:()=>x}))};
 page.evaluate=async(f,arg)=>f(arg);
 try {await (async function(){
 """+HOOK+"""
 for(let i=0;i<1;i++){
 """+WAIT+"""
 }
 }).call({page})}catch(e){if(!events.length)throw e}
 assert.equal(joinedMeeting,kind==='joined');
 return events
}
(async()=>{
 for(const [kind,want] of Object.entries({joined:['joined'],waiting:['pending','admission_timeout'],
 alone:['admission_timeout'],deny:['access_denied'],crash:['browser_failure'],closed:['browser_failure']}))
   assert.deepEqual(await run(kind),want);
 console.log('LOBBY_CRASH_PRESENCE_DENIAL_PASS')
})().catch(e=>{console.error(e);process.exit(1)})
"""
subprocess.run(["node","-e",js],check=True,timeout=8)

capture = b"const evaluateCapture = recordingPage.evaluate(async () => {"
verify_scope(capture + b"return true;})")
for bad in (b"if (deadPage) await signalStage('browser_failure')", b"ownedPage", b"interruptLobby"):
    try:
        verify_scope(capture + bad)
    except ValueError:
        pass
    else:
        raise AssertionError("Browser scope violation accepted")
