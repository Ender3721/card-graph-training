import assert from "node:assert/strict";
import test from "node:test";
import {mergeAt, moveCut, splitAt} from "../web/boundaries.js";

test("moving a cut preserves cards, edges and contiguous source coverage",()=>{
  const graph={nodes:[{id:"A",start:1,end:6},{id:"B",start:7,end:12}],edges:[
    {from:"B",to:"A",type:"依赖",description:"需校对编号。",evidence:[8]}
  ]};
  const original=structuredClone(graph);
  assert.equal(moveCut(graph,7,10),"B");
  assert.deepEqual(graph.nodes,[{id:"A",start:1,end:9},{id:"B",start:10,end:12}]);
  assert.deepEqual(graph.edges,original.edges);
  assert.equal(moveCut(graph,10,1),null);assert.equal(moveCut(graph,10,13),null);
  assert.equal(moveCut(graph,10,7),"B");assert.deepEqual(graph,original);
});

test("inserting and deleting cuts keep related cards reachable",()=>{
  const graph={nodes:[{id:"n1",start:1,end:8},{id:"n3",start:9,end:16}],edges:[]};
  assert.equal(splitAt(graph,5),"n2");assert.equal(splitAt(graph,5),null);
  graph.edges.push({from:"n3",to:"n2",type:"依赖",description:"条件甲",evidence:[6]},
                   {from:"n3",to:"n1",type:"依赖",description:"条件乙",evidence:[2]},
                   {from:"n2",to:"n1",type:"补充",description:"注释",evidence:[3]});
  assert.equal(mergeAt(graph,5),"n1");assert.equal(mergeAt(graph,1),null);
  assert.deepEqual(graph.nodes,[{id:"n1",start:1,end:8},{id:"n3",start:9,end:16}]);
  assert.deepEqual(graph.edges,[{from:"n3",to:"n1",type:"依赖",description:"条件甲 条件乙",evidence:[2,6]}]);
});
