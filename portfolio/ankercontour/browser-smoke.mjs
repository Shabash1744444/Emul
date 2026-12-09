// Real browser regression suite. Run with AC_URL=http://127.0.0.1:8000/portfolio/ankercontour/
// npm install playwright; npx playwright install chromium; node browser-smoke.mjs
import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
const url=process.env.AC_URL||'https://shabash1744444.github.io/Emul/portfolio/ankercontour/';
const output=process.env.AC_SCREENSHOTS||'ac-screenshots';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true});
let passed=0;
try {
for(const viewport of [{width:1440,height:960},{width:390,height:844},{width:320,height:740}]){
 const context=await browser.newContext({viewport,acceptDownloads:true,reducedMotion:'reduce'});
 const page=await context.newPage();const errors=[];
 page.on('pageerror',e=>errors.push(String(e)));
 const check=(v,name)=>{assert.ok(v,viewport.width+': '+name);passed++;console.log('PASS',viewport.width,name)};
 const go=async(hash='home')=>{await page.goto(url+'#'+hash);await page.locator('#siteSearchOpen').waitFor({state:'visible'})};
 const visible=async(sel)=>page.locator(sel).isVisible();
 const text=async(sel)=>page.locator(sel).innerText();
 const click=async(sel)=>page.locator(sel).first().click();
 const fit=async(name)=>check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name+' no horizontal overflow');
 const shot=async(name)=>page.screenshot({path:output+'/'+viewport.width+'-'+name+'.png',fullPage:true});
 await go();await page.locator('#products .product-card').first().waitFor();
 await page.waitForFunction(()=>[...document.querySelectorAll('#products img.packshot-image')].length===3&&[...document.querySelectorAll('#products img.packshot-image')].every(i=>i.complete&&i.naturalWidth>0));check(true,'all three packshots decoded');
 check(await page.locator('#products .product-card').count()===3,'catalog initialized');await fit('home');await shot('home');
 await page.locator('#productSearch').fill('AC EP 0585');check(await page.locator('#products .product-card').count()===1,'normalized article search');check((await text('#catalogOverview')).includes('Точное совпадение: 1 состав'),'exact composition not counted with accessories');check((await text('#accessHeading')).includes('Подходящая оснастка для АК-ЭП58'),'related accessories separate');
 await page.locator('#productSearch').fill('АК-ЭП58');check(await page.locator('#products .product-card').count()===1,'exact Cyrillic name');
 await click('#siteSearchOpen');await page.locator('#siteSearchInput').fill('АК-ЭП58');check((await text('#siteSearchStatus')).includes('Точное совпадение: 1 состав'),'global exact count');check((await text('#siteSearchResults .global-result:first-child')).includes('АК-ЭП58'),'global primary first');check(await visible('.search-related-heading'),'global separate related group');check(await page.locator('#siteSearchResults .global-result').count()<=6,'related brushes grouped rather than noisy SKU list');await click('#siteSearchClose');
 await click('#resetCatalog');await click('[data-filter="ice"]');check(await page.locator('#products .product-card').count()===2,'cold filter');
 await click('#resetCatalog');await click('[data-scope="accessories"]');check(!(await visible('#anchorSection'))&&await visible('#accessSection'),'accessory category');await page.locator('#productSearch').fill('щётка 24');await page.waitForFunction(()=>document.querySelector('#accessories .brush-select')?.value==='brush24');check((await text('#catalogOverview')).includes('1'),'unified brush search');await click('#resetCatalog');await click('#toggleCatalogTools');await page.locator('#sortProducts').selectOption('price');check((await text('#products .product-card:first-child')).includes('АК-ХМ30'),'sorting');
 await click('#view');await click('#view');check(await visible('.compact-product-table'),'actual compact table');await fit('table mode');await click('#view');await click('#toggleCatalogTools');await click('[data-product-cart="500"]');check(!(await visible('#cartPeek')),'adding does not open modal');check((await text('[data-product-cart="500"]')).includes('1'),'cart button updates');
 await click('[data-product-cart="500"]');check(await visible('#cartPeek'),'cart preview opens');await click('#peekItems [data-cart-step="1"]');check((await text('#peekTotal')).replace(/\s/g,'').includes('7800'),'cart preview quantity');
 await shot('cart-preview');await click('#peekContinue');check(!(await visible('#cartPeek')),'cart preview closes');
 await click('#siteSearchOpen');await page.locator('#siteSearchInput').fill('AC CL 24');await click('#siteSearchResults .global-result');await page.waitForFunction(()=>document.querySelector('#accessories .brush-select')?.value==='brush24');check(true,'brush search selects exact size');await click('#accessories [data-add-brush]');
 await go('request');check((await text('#quoteList')).includes('AC-CL-24'),'brush in cart');check((await text('#quoteTotal')).replace(/\s/g,'').includes('8650'),'correct combined total');
 await click('[data-cart-remove="brush24"]');check(!(await text('#quoteList')).includes('AC-CL-24'),'remove');await click('#undoCart');check((await text('#quoteList')).includes('AC-CL-24'),'undo');
 await click('#openCheckout');await page.locator('#checkoutCompany').fill('ООО Тест');await click('#checkoutForm button[type=submit]');check(await visible('#checkoutResult'),'local checkout');
 const request=page.waitForEvent('download');await click('#downloadRequest');check((await request).suggestedFilename().endsWith('.txt'),'request download');await fit('cart');await shot('cart');
 await go('calc');await click('#reset');check(await text('#packs')==='12','reference standard');
 await go();await click('#welcomeGuide');await click('[data-guide="rebar"]');await click('[data-guide-calc="rebar"]');await page.waitForFunction(()=>location.hash==='#calc'&&document.getElementById('type').value==='rebar');check(await page.locator('#product').inputValue()==='500','guide transfers rebar and correct product');await click('#reset');await click('[data-calc-mode="optimal"]');check(await text('#packs')==='10','reference optimal');
 await page.locator('#depth').fill('333');await page.locator('#diam').selectOption('20');check(await page.locator('#depth').inputValue()==='333','depth retained');
 await page.locator('#type').selectOption('rebar');await page.locator('#product').selectOption('100');check(await page.locator('#addCalcQuote').isDisabled(),'incompatible rebar blocked');check(!(await visible('#results'))&&!(await visible('#calcCompare')),'incompatible price and comparison hidden');check(await page.locator('#saveCalc').isDisabled()&&await page.locator('#copyCalc').isDisabled()&&await page.locator('#saveCalcPreset').isDisabled(),'incompatible exports blocked');check(await page.evaluate(()=>specification())==='','incompatible export content absent');
 await click('#calcUseRebar');check(!(await page.locator('#addCalcQuote').isDisabled()),'compatible replacement');
 await click('#saveCalcPreset');check(await visible('#calcHistoryList'),'saved calculation');await fit('calculator');await shot('calculator');
 await go('product-AC-EP-0585');check(await visible('#productPage'),'product route');check(await text('#detailAdd')==='В корзину','consistent cart action on product page');await click('[data-zoom-product="500"]');check(await visible('#productDialog'),'gallery zoom');await click('#closeDialog');await fit('product');await shot('product');
 await go('DEMO-QC');check((await text('#documentPageBody')).includes('Вместе с отгрузочными документами'),'quality policy');await fit('document');await shot('document');
 await go('docs');await page.locator('#docSearch').fill('DEMO QC');check(await page.locator('#documents .library-row').count()===1,'document search');
 await go('review');check(await visible('#supportFAQ'),'customer support');await go('case');check(await visible('#tests'),'portfolio QA');check((await text('#caseDemoBody')).includes('10 туб.'),'case example and calculated result');await click('#caseCalcLink');await page.waitForFunction(()=>location.hash==='#calc'&&document.getElementById('type').value==='rebar');check(await page.locator('#product').inputValue()==='500'&&await page.locator('#diam').inputValue()==='16'&&await page.locator('#drill').inputValue()==='20'&&await page.locator('#depth').inputValue()==='300'&&await page.locator('#count').inputValue()==='100'&&await page.locator('#condition').inputValue()==='standard','case button restores exact geometry and mode');check(await text('#packs')==='10'&&await text('#per')==='45','case result matches scenario');
 await click('#reset');await go('case');await click('#caseDemoBody .case-calc-action');await page.waitForFunction(()=>location.hash==='#calc'&&document.getElementById('type').value==='rebar');check(await text('#packs')==='10','inline example works after reset');
 await go('calc-case-rebar');await page.waitForFunction(()=>location.hash==='#calc');check(await text('#packs')==='10'&&await page.locator('#depth').inputValue()==='300','deep link restores example');await go('case');await click('[data-case-demo="quality"]');check((await text('#caseDemoBody')).includes('с отгрузкой'),'quality example');await click('[data-case-demo="brick"]');check((await text('#caseDemoBody')).includes('Не предложен состав'),'unsupported material example');check((await text('#progress')).includes('Ваши отметки на этом устройстве'),'local QA labels');await fit('case');await shot('case');
 check(errors.length===0,'no uncaught JavaScript errors: '+errors.join('; '));await context.close();
}
console.log('TOTAL PASS',passed);
}finally{await browser.close()}
