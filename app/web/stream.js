export {displayQuotes,reviewedFigureAnswer,parseInlineAnswer} from './quotes.js?v=doc-ai-cloud-v2';
// Parse UTF-8 SSE across arbitrary network boundaries; never accept an unfinished answer.
export async function consumeAnswerStream(response, onEvent) {
  if (!response.ok) throw new Error(`Question request failed (${response.status}).`);
  if (!response.headers.get('content-type')?.includes('text/event-stream')) throw new Error('The server did not return an answer stream.');
  const reader=response.body.getReader(), decoder=new TextDecoder();
  let buffer='', result=null;
  function frame(raw){
    let event='message';const data=[];
    for(const line of raw.split('\n')){
      if(line.startsWith('event:'))event=line.slice(6).trim();
      if(line.startsWith('data:'))data.push(line.slice(5).trimStart());
    }
    if(!data.length)return;
    const payload=JSON.parse(data.join('\n'));
    if(event==='error')throw new Error(payload.message||'Answer stream failed.');
    if(event==='result')result=payload;
    onEvent(event,payload);
  }
  try {
    while(true){
      const {value,done}=await reader.read();
      buffer+=decoder.decode(value,{stream:!done});
      buffer=buffer.replace(/\r\n/g,'\n');
      let end;
      while((end=buffer.indexOf('\n\n'))>=0){frame(buffer.slice(0,end));buffer=buffer.slice(end+2);}
      if(result)return result;
      if(done)break;
    }
    throw new Error('Connection ended before citation verification completed. This draft is unverified.');
  } finally { await reader.cancel().catch(()=>{});reader.releaseLock(); }
}
