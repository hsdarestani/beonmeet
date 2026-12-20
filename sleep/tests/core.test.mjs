import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {recommend,defaults,stats,day,migrate,scenes} from '../public/core.js'
import {nights} from '../public/program.js'
const tracks=JSON.parse(readFileSync(new URL('../public/catalog.json',import.meta.url)))
const d=defaults(),base={tracks,now:new Date(2026,11,22,22).getTime()}
assert.equal(tracks.length,48)
assert.equal(nights.length,30)
assert.equal(new Set(nights.map(n=>n.title)).size,30)
for(const l of nights)assert.ok(l.question&&l.text&&l.activity&&tracks.find(t=>t.id===l.action))
assert.equal(new Set(Array.from({length:8},(_,issue)=>recommend(d,{...base,issue}).title)).size,8)
assert.equal(recommend(d,base).issue,7)
d.profile={issue:1,awaken:1}
assert.equal(recommend(d,base).issue,1)
assert.equal(recommend(d,{...base,now:new Date(2026,11,22,3).getTime()}).issue,3)
d.profile.shift=1
assert.equal(recommend(d,{...base,now:new Date(2026,11,22,3).getTime()}).issue,1)
d.sessions.push({voice:'g0',scene:3,levels:{b2:19},issue:1,help:1,start:base.now-1000,pref:'auto'})
assert.equal(recommend(d,base).levels.b2,19)
d.sessions.push({...d.sessions[0],help:-1})
assert.notEqual(recommend(d,base).levels.b2,19)
d.profile.pref='silent'
assert.deepEqual(recommend(d,base).levels,{})
assert.equal(recommend(d,base).voice,'')
assert.equal(stats(d,7).spread,null)
for(let i=0;i<6;i++)d.logs[day(i)]={q:4,minutes:412,bed:i%2?'23:50':'00:10',coffee:!!(i%2)}
assert.equal(stats(d,7).spread,20)
assert.equal(stats(d,7).info.length,1)
assert.ok(!JSON.stringify(migrate({note:'PRIVATE'})).includes('PRIVATE'))
console.log('Rules, cold start, time, shift, ratings, silence, estimates across midnight, migration and all lesson links passed.')
