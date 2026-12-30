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
