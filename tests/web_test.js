// Test webu: node tests/web_test.js  (potrebuje playwright)
const {chromium}=require('playwright');
const http=require('http'),fs=require('fs'),path=require('path');
const root=path.join(__dirname,'..','docs');let fails=0,n=0;
const ok=(c,m)=>{n++;if(c)console.log('  ✓',m);else{fails++;console.log('  ✗',m)}};
(async()=>{
 const srv=http.createServer((q,r)=>{const f=path.join(root,decodeURIComponent(q.url.split('?')[0]).replace(/\/$/,'/index.html'));fs.readFile(f,(e,d)=>{if(e){r.writeHead(404);r.end();return}r.writeHead(200,{'content-type':f.endsWith('.html')?'text/html; charset=utf-8':'application/json'});r.end(d)})}).listen(0);
 const url=`http://localhost:${srv.address().port}/index.html`;
 const b=await chromium.launch();
 for(const vp of [{width:1366,height:900},{width:390,height:844}]){
  console.log(`\nViewport ${vp.width}px`);
  const p=await b.newPage({viewport:vp,reducedMotion:'reduce'});const errs=[];
  p.on('pageerror',e=>errs.push(e.message));p.on('console',m=>m.type()==='error'&&errs.push(m.text()));
  await p.goto(url);await p.waitForSelector('#list li');
  const count=()=>p.evaluate(()=>{document.querySelectorAll('#list .more').forEach(x=>x.click());return{rows:document.querySelectorAll('#list > li').length,hl:document.querySelectorAll('#list .hl').length,hots:document.querySelectorAll('.hots').length,pkg:document.querySelectorAll('.pkg').length}});
  const data=()=>p.evaluate(()=>{const s=JSON.parse(localStorage.getItem('ls2_f2')||'{}');return s});
  // 1 default: ubytovanie vypnuté -> žiadne hotely
  ok(!(await p.isChecked('#fStay')),'ubytovanie je predvolene vypnuté');
  let c=await count();ok(c.rows>0,`zoznam má riadky (${c.rows})`);
  ok(c.hl===0&&c.hots===0&&c.pkg===0,`bez ubytovania sa hotely nezobrazujú (hl=${c.hl}, hots=${c.hots}, pkg=${c.pkg})`);
  ok(await p.evaluate(()=>document.querySelectorAll('#cards .hl').length===0),'ani v kartách nie sú hotely');
  // 2 obojsmerné predvolene
  ok(await p.getAttribute('#fTrip [data-t="return"]','aria-pressed')==='true','predvolene sú vybrané obojsmerné letenky');
  ok(await p.evaluate(()=>[...document.querySelectorAll('#list > li')].every(li=>/spiatoč|obojsm|↔|noc/i.test(li.textContent))),'všetky riadky sú obojsmerné (majú návrat/noci)');
  // 3 zapnúť ubytovanie
  await p.click('label[for="fStay"]');await p.waitForTimeout(150);
  c=await count();ok(c.rows>0&&c.hl===c.rows,`s ubytovaním má každý riadok hotel (${c.hl}/${c.rows})`);
  await p.click('label[for="fStay"]');await p.waitForTimeout(150);
  c=await count();ok(c.hl===0&&c.hots===0,'po vypnutí hotely zmiznú');
  // 4 krajina
  const first=await p.evaluate(async()=>{const g=document.querySelector('[data-g][aria-pressed=true],[data-g][aria-selected=true]');const D=await (await fetch('data/deals.json')).json();return D.offers.find(o=>o.trip_type==='return').country});
  const name=await p.evaluate(c=>new Intl.DisplayNames(['sk'],{type:'region'}).of(c),first);
  await p.fill('#fCtryIn',name);await p.press('#fCtryIn','Enter');await p.waitForTimeout(150);
  ok(await p.locator('#fCtry .cc').count()===1,`pridaná krajina „${name}“`);
  const cr=await p.evaluate(()=>({n:document.querySelectorAll('#list > li').length}));
  ok(cr.n>0,`filter krajiny ukazuje ${cr.n} ponúk`);
  await p.fill('#fCtryIn','xx neexistuje');await p.press('#fCtryIn','Enter');
  ok(await p.locator('#fCtry .cc').count()===1,'neznáma krajina sa nepridá');
  await p.fill('#fCtryIn','');
  await p.click('#fCtry .cc button');await p.waitForTimeout(150);
  ok(await p.locator('#fCtry .cc').count()===0,'krajinu sa dá odobrať');
  // 5 všetky typy
  await p.click('#fTrip [data-t=""]');await p.waitForTimeout(100);
  const all=await p.locator('#list > li').count();ok(all>=c.rows,`„Všetky“ ukáže aspoň toľko ponúk (${all})`);
  await p.click('#fTrip [data-t="return"]');
  // 6 nastavenia
  await p.evaluate(()=>document.getElementById('nastavenia').scrollIntoView());
  await p.fill('#sCtryIn','Japonsko');await p.press('#sCtryIn','Enter');await p.waitForTimeout(100);
  ok(await p.locator('#sCtry .cc').count()===1,'v nastaveniach sa dá pridať krajina (Japonsko)');
  ok(await p.isChecked('#sReturn'),'nastavenie „len obojsmerné“ je zapnuté');
  ok(await p.isChecked('#dOnly'),'režim „len tieto krajiny“ je predvolený');
  // 7 skupiny
  const tabs=await p.locator('[data-g]').count();
  if(tabs>1){await p.locator('[data-g]').nth(1).click();await p.waitForTimeout(150);ok(await p.locator('#list > li').count()>0,'prepnutie letiska funguje')}
  // 8 bez vodorovného posunu
  ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'stránka nemá vodorovný posun');
  ok(errs.length===0,'žiadne chyby JS'+(errs.length?': '+errs.join(' | '):''));
  await p.close();
 }
 await b.close();srv.close();
 console.log(`\n${n-fails}/${n} OK`);process.exit(fails?1:0);
})();
