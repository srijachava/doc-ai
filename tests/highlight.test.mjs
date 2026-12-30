import test from 'node:test';
import assert from 'node:assert/strict';
import {findRanges,normalizeWithMap,planHighlights,relevantPhrases} from '../app/web/highlight.js';

test('PDF ligatures, spaces, and case map to original character offsets',()=>{
  const text='😀 The ﬁle\n  contains fuzzy sets.';
  const ranges=findRanges(text,['FILE contains']);
  assert.equal(ranges.length,1);
  assert.equal(text.slice(ranges[0].start,ranges[0].end),'ﬁle\n  contains');
  assert.equal(normalizeWithMap('ﬁle').text,'file');
});
test('overlapping matches merge without duplicated markup',()=>{
  const ranges=findRanges('fuzzy sets and fuzzy sets',['fuzzy sets','sets']);
  assert.deepEqual(ranges,[{start:0,end:10},{start:15,end:25}]);
});
test('quotes are preferred to approximate matching',()=>{
  const source={text:'The heading. The actual policy.',highlight_quotes:['actual policy']};
  assert.deepEqual(relevantPhrases(source,['anything'],'question'),['actual policy']);
});
test('sentence selection uses cited claims instead of generic question words',()=>{
  const source={text:'This page has several topics. Membership at 2.5 months is 1. Files use a different encoding.'};
  const phrases=relevantPhrases(source,['The membership at 2.5 months is 1.'],'what is this about');
  assert.ok(phrases.some(p=>p.includes('2.5')));
});
test('missing phrase falls back honestly to matching words',()=>{
  const result=planHighlights('Run-length encoding compresses repeats.',['Encoding is used for long repeats']);
  assert.equal(result.method,'terms');assert.ok(result.ranges.length>0);
});
test('text matching does not interpret uploaded HTML',()=>{
  const text='<script>alert(1)</script> fuzzy sets';
  const matches=findRanges(text,['<script>']);
  assert.equal(text.slice(matches[0].start,matches[0].end),'<script>');
});
