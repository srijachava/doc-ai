import test from 'node:test';
import assert from 'node:assert/strict';
import {consumeAnswerStream} from '../app/web/stream.js';

function response(text,split=3){const data=new TextEncoder().encode(text);return new Response(new ReadableStream({start(controller){for(let n=0;n<data.length;n+=split)controller.enqueue(data.slice(n,n+split));controller.close();}}),{headers:{'content-type':'text/event-stream'}});}
test('SSE handles split UTF-8, comments, and CRLF while preserving verification order',async()=>{
 const events=[];const r=await consumeAnswerStream(response(': heartbeat\r\n\r\nevent: draft\r\ndata: {"answer":"😀 source","verified":false}\r\n\r\nevent: stage\r\ndata: {"stage":"verifying"}\r\n\r\nevent: result\r\ndata: {"verification":[{"supported":false}]}\r\n\r\n',1),(event,data)=>events.push([event,data]));
 assert.deepEqual(events.map(e=>e[0]),['draft','stage','result']);assert.equal(events[0][1].answer,'😀 source');assert.equal(r.verification[0].supported,false);
});
test('an interrupted stream never promotes a draft to a final answer',async()=>{await assert.rejects(consumeAnswerStream(response('event: draft\ndata: {"answer":"draft"}\n\n'),()=>{}),/before citation verification completed/);});
test('server errors fail closed with the draft still unverified',async()=>{await assert.rejects(consumeAnswerStream(response('event: error\ndata: {"message":"Verification failed"}\n\n'),()=>{}),/Verification failed/);});
test('non-streaming failures are rejected',async()=>{await assert.rejects(consumeAnswerStream(new Response('failed',{status:503}),()=>{}),/503/);});
