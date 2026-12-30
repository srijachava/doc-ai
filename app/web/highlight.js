/* Pure text matching helpers: source text is never interpreted as HTML. */
export function normalizeWithMap(input) {
  let text = ''; const starts = [], ends = [];
  for (let i=0;i<input.length;) {
    const char=String.fromCodePoint(input.codePointAt(i)); const end=i+char.length;
    if (char==='\u00ad') { i=end; continue; }
    const expanded=char.normalize('NFKC').toLowerCase();
    for (let j=0;j<expanded.length;j++) {
      const value=expanded[j];
      if (/\s/.test(value)) {
        if (text.endsWith(' ')) { ends[ends.length-1]=end; continue; }
        text+=' ';
      } else text+=value;
      starts.push(i);ends.push(end);
    }
    i=end;
  }
  return {text,starts,ends};
}
export function findRanges(text, phrases, limit=200) {
  const normalized=normalizeWithMap(text);const ranges=[];
  for (const phrase of phrases) {
    const needle=normalizeWithMap(phrase).text.trim();if (!needle) continue;
    let from=0;
    while (ranges.length<limit) {
      const at=normalized.text.indexOf(needle,from);if(at<0)break;
      ranges.push({start:normalized.starts[at],end:normalized.ends[at+needle.length-1]});from=at+Math.max(1,needle.length);
    }
  }
  ranges.sort((a,b)=>a.start-b.start||a.end-b.end);
  const merged=[];
  for(const range of ranges){const last=merged.at(-1);if(last&&range.start<=last.end)last.end=Math.max(last.end,range.end);else merged.push({...range});}
  return merged;
}
const stop=new Set('a an and are as at be been by can could did do does document file for from has have how i in into is it its me of on or pdf please problem question say says should show tell than that the their there these they this those to was were what when where which who why will with would you your'.split(' '));
export function significantWords(text) {return [...new Set((text.normalize('NFKC').toLowerCase().match(/[\p{L}\p{N}]+(?:[.-][\p{L}\p{N}]+)*/gu)||[]).filter(word=>!stop.has(word)&&(word.length>2||/^\d/.test(word))))];}
export function relevantPhrases(source, claims, question) {
  if(source.highlight_quotes?.length)return source.highlight_quotes;
  const target=significantWords(claims.join(' ')||question);if(!target.length)return [source.text.slice(0,300)];
  const segments=typeof Intl.Segmenter==='function'?[...new Intl.Segmenter('en',{granularity:'sentence'}).segment(source.text)].map(s=>s.segment):source.text.split(/(?<=[.!?])\s+/);
  const ranked=segments.map((segment,index)=>{const words=new Set(significantWords(segment));return {segment,index,score:target.reduce((n,w)=>n+(words.has(w)?(/^\d/.test(w)?3:1):0),0)};}).filter(s=>s.segment.trim());
  ranked.sort((a,b)=>b.score-a.score||a.index-b.index);
  const chosen=ranked.filter(s=>s.score>0).slice(0,2).sort((a,b)=>a.index-b.index).map(s=>s.segment.trim());
  return chosen.length?chosen:[source.text.slice(0,300)];
}
export function planHighlights(text, phrases) {
  const exact=findRanges(text,phrases);if(exact.length)return {ranges:exact,method:'passage'};
  return {ranges:findRanges(text,significantWords(phrases.join(' ')).filter(w=>w.length>2)),method:'terms'};
}
