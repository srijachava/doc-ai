import test from 'node:test';
import assert from 'node:assert/strict';
import {displayQuotes} from '../app/web/quotes.js';

test('adjacent exact excerpts preserve names and use Unicode character offsets',()=>{
 const source={text:'😀 The investigator is Dr. Mira Vale.',evidence_quotes:[{text:'The investigator is Dr.',char_start:2,char_end:25,page:2},{text:'Mira Vale.',char_start:26,char_end:36,page:2}]};
 // Compute fixture offsets in Unicode code points, as the Python server does.
 const chars=Array.from(source.text);source.evidence_quotes[0].char_end=chars.indexOf('M')-1;source.evidence_quotes[1].char_start=chars.indexOf('M');source.evidence_quotes[1].char_end=chars.length;
 const quotes=displayQuotes(source);
 assert.equal(quotes.length,1);assert.equal(quotes[0].text,'The investigator is Dr. Mira Vale.');
 assert.equal(source.evidence_quotes[0].text,'The investigator is Dr.');
});
test('nonadjacent source excerpts never invent a connecting quotation',()=>{
 const source={text:'First. Omitted material. Last.',evidence_quotes:[{text:'First.',char_start:0,char_end:6},{text:'Last.',char_start:25,char_end:30}]};
 assert.equal(displayQuotes(source).length,2);
});

test('unverified graph value mappings are withheld from the explanation',async()=>{
 const {reviewedFigureAnswer}=await import('../app/web/quotes.js');
 const result={figure_review:{images_analyzed:false},answer:'Raw answer',verification:[{claim:'Figure 3 compares the models [1].',supported:true},{claim:'Swapped value mappings [1].',supported:false}]};
 assert.deepEqual(reviewedFigureAnswer(result),{text:'Figure 3 compares the models [1].',withheld:1});
 assert.equal(reviewedFigureAnswer({answer:'Regular answer',verification:[]}).text,'Regular answer');
});

test('inline answer formatter renders bold, code, and citations without interpreting HTML',async()=>{
 const {parseInlineAnswer}=await import('../app/web/quotes.js');
 assert.deepEqual(parseInlineAnswer('Use **Retry-After [1]** and `Retry-After: 30` <script>x</script> [2].'),[
  {type:'text',text:'Use '},
  {type:'strong',tokens:[{type:'text',text:'Retry-After '},{type:'citation',number:1,raw:'[1]'}]},
  {type:'text',text:' and '},
  {type:'code',text:'Retry-After: 30'},
  {type:'text',text:' <script>x</script> '},
  {type:'citation',number:2,raw:'[2]'},
  {type:'text',text:'.'},
 ]);
 assert.deepEqual(parseInlineAnswer('`code with [1]` and unmatched **bold'),[
  {type:'code',text:'code with [1]'},
  {type:'text',text:' and unmatched **bold'},
 ]);
});
