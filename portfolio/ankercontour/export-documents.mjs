// Exports the canonical document sheets from the browser, no invented certificates.
import {chromium} from 'playwright';
import {mkdir,writeFile,readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
const output=resolve(process.env.AC_DOCUMENTS||'generated-documents');
const url=process.env.AC_URL||'http://127.0.0.1:8765/';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage({viewport:{width:1200,height:900}});
 await page.goto(url);await page.locator('#siteSearchOpen').waitFor();
 const docs=await page.evaluate(()=>DB.docs.map(d=>({code:d.code,title:d.title})));
 for(const doc of docs){
  await page.goto(url+'#'+doc.code);await page.locator('#documentPage .document-sheet').waitFor({state:'visible'});
  await page.evaluate(code=>{const d=DB.docs.find(x=>x.code===code);const sheet=document.getElementById('printSheet');sheet.innerHTML='<div class="print-document" data-print-code="'+d.code+'">'+docSheetAC(d).replace('id="documentTitle"','')+'</div>';document.body.classList.add('printing-doc');},doc.code);
  await page.emulateMedia({media:'print'});
  await page.addStyleTag({content:'@page{size:A4;margin:16mm}html,body{background:white!important;color:#111!important}body.printing-doc{display:block!important}body.printing-doc #printSheet{padding:0!important;margin:0!important}#printSheet .document-head{margin-bottom:14px}#printSheet .document-warning{margin:12px 0 15px}#printSheet .document-block{margin:15px 0}#printSheet .document-block p{font-size:10.5pt;line-height:1.55}#printSheet h1{font-size:20pt;line-height:1.2}#printSheet .document-block h2{font-size:13pt}#printSheet .technical-table{font-size:9.5pt}#printSheet .technical-table td,#printSheet .technical-table th{padding:6px}#printSheet .doc-sheet-footer{font-size:8pt}#printSheet .technical-diagram{max-height:160px;width:auto;max-width:100%}#printSheet .document-block{break-inside:auto!important}#printSheet .technical-table tr,#printSheet .technical-diagram{break-inside:avoid}#printSheet h2{break-after:avoid}'});
  await page.evaluate(()=>document.fonts.ready);
  await page.pdf({path:resolve(output,doc.code+'.pdf'),format:'A4',printBackground:true,preferCSSPageSize:true});
  await page.evaluate(()=>document.body.classList.remove('printing-doc'));await page.emulateMedia({media:'screen'});
  console.log('EXPORTED',doc.code,doc.title);
 }
 await writeFile(resolve(output,'registry.json'),JSON.stringify(docs,null,2),'utf8');
 await writeFile(resolve(output,'source-index.html'),await readFile('index.html'));
 console.log('TOTAL PDF',docs.length);
}finally{await browser.close()}
