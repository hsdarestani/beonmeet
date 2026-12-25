'use strict';
// Exercise the actual isolated callback parser, with no listener or disk writes.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {EventEmitter}=require('node:events');
let handler;
const stubs={
  http:{createServer(fn){handler=fn;return {listen(){}};}},
  fs:{mkdirSync(){},appendFileSync(){}},path:require('node:path')
};
require('node:vm').runInNewContext(fs.readFileSync(__dirname+'/real_meet_qa_callback_sink.js','utf8'),
  {require:name=>stubs[name]});
function call(payload){
  const req=new EventEmitter();
  Object.assign(req,payload?{method:'POST',url:'/internal/recording-started'}:{method:'GET',url:'/health'});
  let result;
  handler(req,{writeHead(code){assert.equal(code,200)},end(v){result=JSON.parse(v)}});
  if(payload){req.emit('data',JSON.stringify({userId:'qa_lane_2',...payload}));req.emit('end')}
  return result;
}
call({stage:'browser_failure'});
assert.equal(call().start,0);
call({stage:'joined'});
call({captureBytes:0});
assert.equal(call().joined,true);
assert.equal(call().start,0);
call({captureBytes:1500});
assert.equal(call().start,1);
console.log('QA_STAGE_IS_NOT_MEDIA_PASS');
