// Server quote offsets count Unicode characters; JS string offsets count UTF-16 units.
export function displayQuotes(source){
  const characters=Array.from(source.text), result=[];
  for(const quote of [...(source.evidence_quotes||[])].sort((a,b)=>a.char_start-b.char_start)){
    const previous=result.at(-1);
    if(previous&&quote.char_start>=previous.char_end&&quote.char_end-previous.char_start<=600&&!characters.slice(previous.char_end,quote.char_start).join('').trim()){
      previous.char_end=quote.char_end;
      previous.text=characters.slice(previous.char_start,previous.char_end).join('');
    } else result.push({...quote});
  }
  return result;
}

// Keep unverified graph details in the review panel, rather than presenting them as facts.
export function reviewedFigureAnswer(result){
  if(!result.figure_review||result.abstained)return {text:result.answer,withheld:0};
  const claims=new Map();
  for(const verdict of result.verification){
    if(!claims.has(verdict.claim))claims.set(verdict.claim,[]);
    claims.get(verdict.claim).push(verdict.supported);
  }
  const included=[...claims].filter(([,checks])=>checks.length&&checks.every(Boolean));
  return {text:included.map(([claim])=>claim).join('\n\n')||'No graph statements passed verification. Inspect the quoted source and original page.',withheld:claims.size-included.length};
}

function parseCitationsOnly(text){
  const tokens=[], pattern=/\[(\d+)\]/g;
  let offset=0;
  for(const match of text.matchAll(pattern)){
    if(match.index>offset)tokens.push({type:'text',text:text.slice(offset,match.index)});
    tokens.push({type:'citation',number:Number(match[1]),raw:match[0]});
    offset=match.index+match[0].length;
  }
  if(offset<text.length)tokens.push({type:'text',text:text.slice(offset)});
  return tokens;
}

// Tokenize inline **bold**, `code`, and [n] citations without ever interpreting HTML.
export function parseInlineAnswer(text){
  const value=String(text??''), tokens=[];
  const pattern=/`([^`\n]+)`|\*\*([^*\n]+(?:\*(?!\*)[^*\n]*)*)\*\*|\[(\d+)\]/g;
  let offset=0;
  for(const match of value.matchAll(pattern)){
    if(match.index>offset)tokens.push({type:'text',text:value.slice(offset,match.index)});
    if(match[1]!==undefined)tokens.push({type:'code',text:match[1]});
    else if(match[2]!==undefined)tokens.push({type:'strong',tokens:parseCitationsOnly(match[2])});
    else tokens.push({type:'citation',number:Number(match[3]),raw:match[0]});
    offset=match.index+match[0].length;
  }
  if(offset<value.length)tokens.push({type:'text',text:value.slice(offset)});
  return tokens;
}
