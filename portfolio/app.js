(()=>{
"use strict";
const D=window.PORTFOLIO,M=window.PORTFOLIO_MEDIA||{},$=(s,r=document)=>r.querySelector(s),esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])),norm=s=>String(s??"").toLowerCase().replace(/ё/g,"е").replace(/[’'‘]/g,""),page=document.body.dataset.page;
const project=id=>[...D.projects,...(D.experiments||[])].find(p=>p.id===id);
const searchMatch=(x,query)=>norm(JSON.stringify(x)).includes(norm(query.trim()));
const media=(key)=>M[key]||"";
document.querySelectorAll("[data-media]").forEach(e=>{if(media(e.dataset.media))e.src=media(e.dataset.media)});
document.querySelectorAll("[data-download]").forEach(e=>{if(media(e.dataset.download))e.href=media(e.dataset.download)});
const nav=$('.top nav');
const theme=document.createElement('button');theme.type='button';theme.className='theme-toggle';theme.setAttribute('aria-label','Переключить тему');
const apply=t=>{document.documentElement.dataset.theme=t;theme.textContent=t==='light'?'◑':'◐';theme.setAttribute('aria-pressed',String(t==='light'));try{localStorage.setItem('portfolio-theme',t)}catch{}};
if(nav){nav.append(theme);try{apply(localStorage.getItem('portfolio-theme')||'dark')}catch{apply('dark')}
theme.addEventListener('click',()=>apply(document.documentElement.dataset.theme==='light'?'dark':'light'));
const mob=document.createElement('nav');mob.className='mobile-nav';mob.setAttribute('aria-label','Разделы сайта');mob.innerHTML='<a href="index.html" data-mobile="home">Проекты</a><a href="index.html#studio" data-mobile="studio">AI Studio</a><a href="reports.html" data-mobile="reports">Испытания</a><a href="journal.html" data-mobile="journal">Дневник</a>';document.body.append(mob);
const active=()=>{const v=page==='home'&&['#studio','#reports'].includes(location.hash)?'studio':page==='roadmap'?'studio':page;document.querySelectorAll('[data-nav],[data-mobile]').forEach(x=>{x.removeAttribute('aria-current');if((x.dataset.nav||x.dataset.mobile)===v)x.setAttribute('aria-current','page')})};
addEventListener('hashchange',active);addEventListener('popstate',active);active();}
const gallery=photos=>Array.isArray(photos)&&photos.some(x=>media(x.key))?'<div class="build-gallery">'+photos.filter(x=>media(x.key)).map(x=>'<figure class="'+(x.style==='wide'?'wide':'')+'"><img src="'+esc(media(x.key))+'" alt="'+esc(x.alt)+'" loading="lazy"><figcaption>'+esc(x.caption||x.alt)+'</figcaption></figure>').join('')+'</div>':'';
const linkButton=(label,href,kind="",download=false)=>'<a class="btn '+kind+'" href="'+esc(href)+'"'+(download?' download':/^https?:/.test(href)?' target="_blank" rel="noopener"':'')+'>'+esc(label)+'</a>';
const paragraphs=(s)=>{const a=String(s??'').match(/[^]+?(?:[.!?](?=\s+\p{Lu}|$)|$)/gu)||[String(s??'')];if(String(s).length<700)return '<p>'+esc(s)+'</p>';const out=[];for(let i=0;i<a.length;i+=3)out.push('<p>'+esc(a.slice(i,i+3).join('').trim())+'</p>');return out.join('')};
const demo=p=>p.link?linkButton(p.id==='arcade'?'Запустить':'Открыть демо',p.link,'primary'):'';
const actions=p=>demo(p)+(p.links||[]).map(x=>linkButton(x.label,x.href,x.download?'primary':'',x.download)).join('')+((D.journal||[]).some(j=>j.project===p.id)&&p.id!=='studio'?linkButton('Дневник','journal.html?project='+encodeURIComponent(p.id)):'');
const details=p=>[
 ["Задача",p.goal],["Решение и результат",p.done],["Применение",p.value],["Состояние",p.stage],["Время",p.time],["Ограничения",p.limit],["Следующий шаг",p.next]
].filter(([,v])=>v).map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+paragraphs(v)+'</dd>').join('');
const card=p=>{const photo=p.photos?.find(x=>media(x.key));return '<article id="project-'+esc(p.id)+'" class="project compact-card"><div class="card-top"><span class="pill">'+esc(p.status)+'</span></div>'+(photo?'<div class="card-photo"><img src="'+esc(media(photo.key))+'" alt="'+esc(photo.alt)+'" loading="lazy"></div>':'')+'<h3><button class="project-title" type="button" data-open-project="'+esc(p.id)+'">'+esc(p.title)+'</button></h3><p class="teaser">'+esc(p.goal)+'</p><div class="actions card-actions"><button class="btn details-btn" data-open-project="'+esc(p.id)+'" type="button">Подробнее</button>'+(p.link?linkButton(p.id==='arcade'?'Запустить':'Демо',p.link,'compact-demo'):'')+'</div></article>'};
const panel=document.createElement('dialog');panel.className='project-panel';panel.setAttribute('aria-labelledby','panel-title');panel.innerHTML='<div class="panel-top"><div><div class="panel-meta" id="panel-meta"></div><h2 id="panel-title"></h2></div><button type="button" class="panel-close" aria-label="Закрыть карточку">×</button></div><div class="panel-scroll" id="panel-content"></div>';document.body.append(panel);
let opener=null,activeId=null;const projectHash=id=>'#project-'+id;
function openPanel(id,push=true,trigger=null){
 const p=project(id);if(!p)return;if(!panel.open)opener=trigger||document.activeElement;activeId=p.id;
 $('#panel-title').textContent=p.title;$('#panel-meta').textContent=p.status;
 const a=actions(p);
 $('#panel-content').innerHTML=(a||p.proof?'<section class="panel-verify">'+(p.proof?'<p>'+esc(p.proof)+'</p>':'')+'<div class="actions">'+a+'<button class="btn copy-project" type="button">Копировать ссылку</button></div><p class="copy-status" role="status" aria-live="polite"></p></section>':'<button class="btn copy-project" type="button">Копировать ссылку</button><p class="copy-status" role="status"></p>')+gallery(p.photos)+'<dl class="details-body panel-details">'+details(p)+'</dl>'+(p.notes||[]).map(n=>'<section class="tech-note"><h3>'+esc(n.title)+'</h3>'+paragraphs(n.text)+'</section>').join('');
 $('#panel-content').scrollTop=0;if(!panel.open)panel.showModal();document.body.classList.add('panel-open');$('.panel-close',panel).focus({preventScroll:true});enableZoom(panel);if(push&&location.hash!==projectHash(id))history.pushState({portfolioPanel:true},'',projectHash(id));
}
function hidePanel(){const old=opener;activeId=null;opener=null;if(panel.open)panel.close();document.body.classList.remove('panel-open');if(old?.isConnected)old.focus({preventScroll:true})}
function requestClose(){if(location.hash.startsWith('#project-')){if(history.state?.portfolioPanel)history.back();else{history.replaceState(null,'',location.pathname+location.search);hidePanel()}}else hidePanel()}
$('.panel-close',panel).addEventListener('click',requestClose);panel.addEventListener('cancel',e=>{e.preventDefault();requestClose()});panel.addEventListener('click',e=>{if(e.target===panel)requestClose();if(e.target.closest('.copy-project')){const u=new URL(location.href);u.hash=projectHash(activeId);const copy=async()=>{try{await navigator.clipboard.writeText(u.href);$('.copy-status',panel).textContent='Ссылка скопирована'}catch{const t=document.createElement('input');t.value=u.href;t.readOnly=true;t.className='copy-fallback';$('.copy-status',panel).replaceChildren(t);t.focus();t.select()}};copy()}});
function syncPanel(){const h=location.hash;const id=h.startsWith('#project-')?h.slice(9):'';if(project(id)&&['home','reports'].includes(page)){if(activeId!==id||!panel.open)openPanel(id,false)}else if(panel.open)hidePanel()}
addEventListener('popstate',syncPanel);addEventListener('hashchange',syncPanel);
const zoom=document.createElement('dialog');zoom.className='photo-zoom';zoom.setAttribute('aria-label','Фотография проекта');zoom.innerHTML='<button class="panel-close" type="button" aria-label="Закрыть фотографию">×</button><img alt=""><p></p>';document.body.append(zoom);
let zoomSource=null;
function zoomImage(img){zoomSource=img;const im=$('img',zoom);im.src=img.currentSrc||img.src;im.alt=img.alt||'Фото';$('p',zoom).textContent=img.closest('figure')?.querySelector('figcaption')?.textContent||im.alt;zoom.showModal();$('.panel-close',zoom).focus()}
$('.panel-close',zoom).addEventListener('click',()=>zoom.close());zoom.addEventListener('click',e=>{if(e.target===zoom)zoom.close()});zoom.addEventListener('close',()=>{if(zoomSource?.isConnected)zoomSource.focus({preventScroll:true})});
function enableZoom(root=document){root.querySelectorAll('.build-gallery img,.image img,.cases img,.entry-image,.card-photo img').forEach(im=>{im.tabIndex=0;im.setAttribute('role','button');im.classList.add('zoomable');im.setAttribute('aria-label','Увеличить: '+im.alt)})}
document.addEventListener('click',e=>{const im=e.target.closest('img.zoomable');if(im)zoomImage(im);const button=e.target.closest('[data-open-project]');if(button){e.preventDefault();openPanel(button.dataset.openProject,true,button)}});
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches('img.zoomable')){e.preventDefault();zoomImage(e.target)}});
if(page==='home'){
 const q=$('#query'),cat=$('#category'),check=$('#demos');D.groups.forEach(g=>cat.add(new Option(g.title,g.id)));
 const render=()=>{let total=0;$('#project-grid').innerHTML=D.groups.filter(g=>!cat.value||g.id===cat.value).map(g=>{
  const list=g.ids.map(project).filter(p=>p&&(!check.checked||p.link)&&searchMatch(p,q.value));if(!list.length)return '';total+=list.length;
  return '<section class="project-group" id="'+esc(g.id)+'"><div class="section-title"><div><h2>'+esc(g.title)+'</h2><p class="muted">'+esc(g.description)+'</p></div></div><div class="projects">'+list.map(card).join('')+'</div></section>';
 }).join('')||'<p class="empty">Ничего не найдено. Измените фильтр.</p>';$('#project-count').textContent=total?'Найдено подходящих проектов':'Ничего не найдено';enableZoom($('#project-grid'))};
 [q,cat,check].forEach(e=>e.addEventListener('input',render));render();
 document.querySelectorAll('.section-nav a[href^="#"]').forEach(a=>a.addEventListener('click',()=>{if(a.hash!=='#studio'&&(q.value||cat.value||check.checked)){q.value='';cat.value='';check.checked=false;render()}}));
 $('#timeline').innerHTML=[['2024','CatalogFlow','Рабочий поисковый каталог; около месяца.'],['2025','Arcade Hub и инженерные работы','Игровая оболочка, физические устройства и ремонт электроники.'],['2026','Прикладные инструменты','Калькулятор, PDF, сайт и справочный каталог.'],['Декабрь 2026','AI Studio','Публичная J757 и отдельные испытания локального агента.']].map(([d,t,x])=>'<div class="timeline-item"><b>'+esc(d)+'</b><div><strong>'+esc(t)+'</strong><p>'+esc(x)+'</p></div></div>').join('');
}
if(page==='reports'){
 $('#business-report').innerHTML='<div class="report-summary">'+card(project('business-skills-lab'))+'</div>';
 $('#component-grid').innerHTML=['dot','mobile'].map(id=>card(project(id))).join('');
 $('#cad-report').innerHTML='<div class="report-summary">'+card(project('cad'))+'</div>';
}
const isTest=j=>['studio','dot','mobile','cad','business-skills-lab'].includes(j.project)||j.project==='arcade'&&j.title==='ИИ как второй игрок';
if(page==='journal'){
 const sel=$('#journal-project'),type=$('#journal-type'),q=$('#journal-query'),params=new URLSearchParams(location.search);
 [...new Set(D.journal.map(x=>x.project))].sort((a,b)=>(project(a)?.title||a).localeCompare(project(b)?.title||b,'ru')).forEach(id=>sel.add(new Option(project(id)?.title||id,id)));
 if(Array.from(sel.options).some(o=>o.value===params.get('project')))sel.value=params.get('project');
 if(['projects','tests'].includes(params.get('type')))type.value=params.get('type');
 const record=x=>'<details class="entry"><summary><span class="date">'+esc(x.date)+'</span><div><span class="group">'+esc(project(x.project)?.title||x.project)+'</span><h3>'+esc(x.title)+'</h3></div></summary><div class="entry-body">'+[['Результат',x.result],['Ограничения',x.limit],['Следующий шаг',x.next]].filter(([,v])=>v).map(([k,v])=>'<section><h4>'+esc(k)+'</h4>'+paragraphs(v)+'</section>').join('')+gallery(x.photos)+(x.media&&media(x.media)?'<img class="entry-image" src="'+esc(media(x.media))+'" alt="Иллюстрация к записи '+esc(x.title)+'">':'')+(x.media==='cad'?'<div class="actions">'+linkButton('STEP',M.step,'',true)+linkButton('STL',M.stl,'',true)+'</div>':'')+(x.case_url?'<div class="actions">'+linkButton('Полный отчёт',x.case_url)+'</div>':'')+(project(x.project)?.link?'<div class="actions">'+demo(project(x.project))+'</div>':'')+'</div></details>';
 const render=()=>{const rows=D.journal.filter(x=>(!sel.value||x.project===sel.value)&&(!type.value||(type.value==='tests')===isTest(x))&&searchMatch(x,q.value));$('#journal-count').textContent=rows.length?'Записи найдены':'Записей нет';$('#journal-list').innerHTML=rows.length?rows.map(record).join(''):'<p class="empty">Записи не найдены.</p>';enableZoom($('#journal-list'));const url=new URL(location.href);for(const [k,v] of [['project',sel.value],['type',type.value]])v?url.searchParams.set(k,v):url.searchParams.delete(k);history.replaceState(history.state,'',url)};
 [sel,type,q].forEach(e=>e.addEventListener('input',render));render();
}
if(page==='roadmap')$('#road-list').innerHTML=D.roadmap.map(r=>'<article class="road-step"><h3>'+esc(r.title.replace(/^\d+\.\s*/,''))+'</h3><ul>'+r.steps.map(t=>'<li>'+esc(t)+'</li>').join('')+'</ul><p class="accept"><strong>Критерий готовности:</strong> '+esc(r.accept)+'</p></article>').join('');
enableZoom();syncPanel();
})();
