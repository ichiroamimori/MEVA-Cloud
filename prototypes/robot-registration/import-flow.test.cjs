// Lightweight state-flow checks; not a substitute for real browser/drop testing.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const elements=new Map();
function element(key){if(!elements.has(key))elements.set(key,{innerHTML:'',style:{},value:'',listeners:{},addEventListener(type,fn,capture){(this.listeners[type]??=[]).push({fn,capture})},setAttribute(){}});return elements.get(key)}
const window={addEventListener(){}};
const ctx=vm.createContext({document:{querySelector:element,documentElement:{lang:'ja'}},window,structuredClone,setTimeout,clearTimeout,setInterval,clearInterval,console});
for(const file of ['app.js','import-workflow.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,file),'utf8'),ctx);
const run=s=>vm.runInContext(s,ctx);
const capture=element('#app').listeners.click.find(x=>x.capture).fn;
function action(name){capture({target:{closest:()=>({dataset:{import:name}})},preventDefault(){},stopImmediatePropagation(){}})}
function change(id,value,checked){for(const {fn} of element('#app').listeners.change)fn({target:{id,value,checked,dataset:{}}})}
run("draft={name:'Test Robot',maker:'Lab',scope:'personal',files:[],review:false};stage=1;registration()");
action('sample');action('verify');assert.equal(run('stage'),2);assert.equal(run('draft.importState.verified'),false);
const before=run('robots.length');action('register');assert.equal(run('robots.length'),before);
action('missing-sample');assert.equal(run('draft.importState.verified'),false);
change('reference-file','demo/meshes/torso.stl');action('assign');assert.equal(run('draft.importState.verified'),false);
action('verify');assert.equal(run('draft.importState.verified'),true);action('register');assert.equal(run('robots.length'),before);
change('pose-reviewed','',true);action('register');assert.equal(run('robots.length'),before);assert.equal(run('stage'),0);run('stage=1;generated=true;connect()');assert.match(element('#app').innerHTML,/阿波踊り/);
run('stage=1;registration()');change('import-model','demo/robot.xml');assert.equal(run('draft.importState.verified'),false);assert.equal(run('draft.importState.review'),false);
ctx.document.getElementById=element;
element('#app').querySelectorAll=()=>[];
run('stage=2;showDance()');
element('install-now').onclick();
assert.equal(run('robots.length'),before);
element('review-motion').checked=true;
element('review-motion').onchange();
element('install-now').onclick();
assert.equal(run('robots.length'),before+1);
assert.match(element('#app').innerHTML,/インストール完了/);
assert.equal(run('robots.at(-1).ready'),true);
console.log('PASS: verification, pose review, motion confirmation and installation');
