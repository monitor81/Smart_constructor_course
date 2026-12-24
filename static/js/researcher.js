const rq=s=>document.querySelector(s);
let researchConfig=null, activeReport=null, reviewState=null, pollResearch=null;
const modeName={course:'Актуальность курса',lecture:'Достоверность лекции'};
function researchMessage(text,error=true){
  const el=rq('#research-message');el.textContent=text;el.style.color=error?'#a52d3a':'#287349';
}
function selectedTopics(){return [...document.querySelectorAll('#topic-list input:checked')].map(x=>x.value);}
function updateResearchForm(){
  const lecture=rq('#research-mode').value==='lecture', selected=rq('#research-scope').value==='selected';
  rq('#course-options').hidden=lecture;rq('#lecture-options').hidden=!lecture;
  rq('#research-days').disabled=lecture;rq('#topic-options').hidden=lecture||!selected;
  const model=researchConfig?.models.find(m=>m.id===rq('#research-model').value);
  const lid=rq('#research-lecture').value, l=researchConfig?.lectures.find(x=>x.id===lid);
  rq('#lecture-hint').textContent=l?(l.has_theory?'Будет проверена последняя сохранённая версия.':'У лекции пока нет сохранённого теоретического материала.'):'';
  rq('#model-hint').textContent=model?.reason||(!researchConfig?.models.length?'Добавьте подключение в Настройках → ИИ-модели.':'');
  const budget=Number(rq('#research-budget').value), running=!!document.querySelector('#research-history [data-running="true"]');
  rq('#research-start').disabled=!model||!!model.reason||running||!Number.isInteger(budget)||budget<1||budget>100000000||
    (lecture?(!l||!l.has_theory):(selected&&!selectedTopics().length))||
    (!lecture&&(!Number.isInteger(Number(rq('#research-days').value))||Number(rq('#research-days').value)<1||Number(rq('#research-days').value)>3650));
}
async function loadResearchConfig(){
  researchConfig=await api('/api/researcher/config');
  rq('#research-model').innerHTML='<option value="">Выберите подключение</option>'+researchConfig.models.map(m=>
    '<option value="'+esc(m.id)+'">'+esc(m.label+' · '+m.model)+(m.reason?' · недоступно':'')+'</option>').join('');
  rq('#research-lecture').innerHTML='<option value="">Выберите лекцию</option>'+researchConfig.lectures.map(l=>
    '<option value="'+esc(l.id)+'">'+esc(l.number+' · '+l.title)+(l.has_theory?'':' · нет материала')+'</option>').join('');
  rq('#topic-list').innerHTML=researchConfig.topics.map(t=>'<label><input type="checkbox" value="'+esc(t.number)+'"> '+
    esc(t.number+'. '+t.title+' · лекций: '+t.count)+'</label>').join('');
  updateResearchForm();
}
async function loadHistory(){
  const {runs}=await api('/api/researcher/runs');
  rq('#research-history').innerHTML=runs.length?runs.map(r=>'<div class="research-history-row"><span>'+
    esc(new Date(r.started).toLocaleString('ru-RU')+' · '+modeName[r.mode]+' · '+(r.display_status||r.status))+'</span>'+
    '<button class="btn compact" data-run="'+r.id+'" data-running="'+(r.status==='Выполняется')+'">Отчёт</button></div>').join(''):
    '<p class="research-hint">Проверок пока нет.</p>';
  updateResearchForm();
  clearTimeout(pollResearch);
  if(runs.some(r=>r.status==='Выполняется'))pollResearch=setTimeout(async()=>{
    try{await loadHistory();if(activeReport)await showReport(activeReport);}catch(e){researchMessage(e.message);}
  },2000);
}
function quote(text){return '<div class="research-quote">'+esc(text)+'</div>';}
function renderFinding(f,source){
  const evidence=source?.evidence.find(e=>e.id===f.evidence_id);
  const selectable=f.parts.filter(p=>!['Принято','Отклонено'].includes(p.status));
  const parts=f.parts.map(p=>'<div><label><input type="checkbox" data-part="'+p.id+'" '+
    (selectable.includes(p)?'checked':'disabled')+(f.dependent?' disabled':'')+'> '+
    esc((p.kind==='map'?'Карта':'Теория')+' · '+p.section+' · '+p.status)+'</label>'+
    quote(p.original)+(p.operation==='insert_after'?'<p class="research-hint">Вставить после фрагмента</p>':'')+
    quote(p.replacement)+'</div>').join('');
  return '<article class="research-finding" data-finding="'+f.id+'"><h3>'+esc(f.title)+'</h3>'+
    '<p>'+esc(f.lecture.replace('_','.')+' · '+f.status+' · '+f.decision)+'</p>'+quote(f.claim)+
    '<p>'+esc(f.reason)+'</p>'+(f.review_note?'<p class="research-hint">'+esc(f.review_note)+'</p>':'')+
    (source?'<p><a target="_blank" rel="noopener noreferrer" href="'+esc(source.url)+'">'+
    esc(source.title)+'</a> · '+esc(source.preprint?'Препринт · ':'')+esc(source.published||'Дата публикации неизвестна')+
    (source.updated?' · обновлено '+esc(source.updated):'')+
    (source.coverage?' · '+esc(source.coverage):'')+(evidence?.section?' · '+esc(evidence.section):'')+
    ' · проверено '+esc(new Date(source.checked).toLocaleDateString('ru-RU'))+'</p>'+quote(f.quote):'')+
    (parts?'<details><summary>Предлагаемые изменения</summary>'+parts+'</details>':'')+
    (selectable.length?'<div class="research-actions"><button class="btn primary compact" data-decision="accept">Принять</button>'+
    '<button class="btn compact" data-decision="edit">Изменить и принять</button>'+
    '<button class="btn compact" data-decision="reject">Отклонить</button></div>':'')+'</article>';
}
async function showReport(id){
  const r=await api('/api/researcher/runs/'+id);activeReport=id;
  const b=r.budget, sourceMap=new Map(r.sources.map(s=>[s.id,s]));
  rq('#research-report').hidden=false;
  const d=r.diagnostics;
  rq('#research-report').innerHTML='<h2>Отчёт проверки</h2><p>'+esc(modeName[r.mode]+' · '+(r.display_status||r.status))+'</p>'+
    (r.period.start?'<p>'+esc('Период поиска '+r.period.start+' — '+r.period.end)+
      (r.scope==='selected'?' · темы '+esc(r.topics.join(', ')):' · весь курс')+'</p>':'')+
    '<p>'+esc(r.model.label+' · '+r.model.model)+'</p><p>'+esc('Лимит '+b.limit+' · вход '+b.input+
    ' · выход '+b.output+' · неуточнённый резерв '+b.uncertain)+'</p>'+
    '<p>'+esc(r.search.mode+' · исключено '+r.search.excluded+' · недоступно '+r.search.unavailable+
    ' · пропущено фрагментов '+r.search.skipped_blocks)+'</p>'+
    (r.limitation?'<p>'+esc(r.limitation)+'</p>':'')+
    (d?'<p class="research-hint">'+esc('Порция '+d.portion+' · попытка '+d.attempt+' · finish_reason '+d.finish_reason+
      ' · символов '+d.response_chars+(d.line?' · строка '+d.line+', столбец '+d.column:''))+'</p>':'')+
    (r.resume?.available?'<button class="btn primary" data-resume="'+r.id+'">Продолжить проверку</button>':
      r.resume?.reason?'<p class="research-hint">'+esc(r.resume.reason)+'</p>':'')+
    '<details><summary>Охват лекций</summary>'+r.coverage.map(c=>'<p>'+esc(c.lecture.replace('_','.')+' · '+c.title+
      ' · '+c.status+' · '+c.checked+' из '+c.total)+'</p>'+
      (c.unchecked?.length?'<details><summary>Непроверенные фрагменты</summary><ul>'+c.unchecked.map(u=>
        '<li>'+esc(u.section+' · '+u.preview+(u.excluded?' · источник не допущен':''))+'</li>').join('')+'</ul></details>':'')).join('')+'</details>'+
    '<details><summary>Редакция инструкций</summary><p>'+esc(r.instructions.file+' · '+r.instructions.sha256)+'</p>'+
    '<p>'+esc('Запрос '+r.instructions.prompt_sha256)+'</p><p>'+esc('Источники '+r.instructions.sources_sha256)+'</p></details>'+
    '<h3>Находки</h3>'+(r.findings.length?r.findings.map(f=>renderFinding(f,sourceMap.get(f.source_id))).join(''):
      '<p>Находок пока нет.</p>')+(r.hidden_findings?'<p>Часть находок скрыта после изменения допуска источников.</p>':'')+
    (r.revoked_sources?'<p>Утратили допуск источники: '+esc(r.revoked_sources)+'. Ссылки скрыты.</p>':'')+
    '<p id="report-error" role="alert"></p>';
}
function reportError(message){const el=rq('#report-error');if(el)el.textContent=message;}
async function requestPlan(){
  const s=reviewState;
  const plan=await api('/api/researcher/runs/'+s.run+'/preview',
    {finding:s.finding,parts:s.parts,edits:s.edits,manual:s.manual});
  s.plan=plan;renderPlan();
}
function renderPlan(){
  const s=reviewState, box=rq('#review-content');
  const conflicts=s.plan.entries.filter(e=>e.state==='conflict');
  box.innerHTML=s.plan.entries.map(e=>'<div class="review-part"><h3>'+esc(e.section||'Фрагмент')+'</h3>'+
    '<p>Исходный фрагмент</p>'+quote(e.original)+'<p>Текущая редакция</p>'+quote(e.current||'Место не определено')+
    '<p>Предложение</p>'+quote(e.proposed)+(e.state==='conflict'?
      '<p>Выберите точное место и составьте итоговый текст.</p><select data-target="'+e.id+'"><option value="">Выберите фрагмент</option>'+
      e.candidates.map(c=>'<option value="'+c.id+'">'+esc(c.section+' · '+c.text.slice(0,100))+'</option>').join('')+'</select>'+
      '<textarea data-manual="'+e.id+'" placeholder="Итоговый текст"></textarea>':
      '<p class="research-hint">'+esc({safe:'Готово к применению',merge:'Объединено с ручными изменениями',already:'Уже применено'}[e.state]||'')+'</p>')+'</div>').join('');
  rq('#review-confirm').textContent=conflicts.length?'Обновить предпросмотр':'Подтвердить';
  rq('#review-confirm').disabled=false;
  for(const select of box.querySelectorAll('[data-target]')){
    select.onchange=()=>{
      const e=s.plan.entries.find(x=>x.id===select.dataset.target), c=e.candidates.find(x=>x.id===select.value);
      box.querySelector('[data-manual="'+e.id+'"]').value=c?.text||'';
    };
  }
}
async function openReview(finding,parts,edit){
  reviewState={run:activeReport,finding:finding.id,parts:parts.map(p=>p.id),edits:{},manual:{},plan:null};
  rq('#review-error').textContent='';rq('#review-confirm').disabled=false;
  if(edit){
    rq('#review-content').innerHTML=parts.map(p=>'<div class="review-part"><p>'+esc(p.section)+'</p>'+
      '<label>Предлагаемый текст<textarea data-edit="'+p.id+'">'+esc(p.replacement)+'</textarea></label></div>').join('');
    rq('#review-confirm').textContent='Предпросмотр';rq('#research-review').showModal();
  }else{
    await requestPlan();rq('#research-review').showModal();
  }
}
rq('#review-close').onclick=()=>rq('#research-review').close();
rq('#review-confirm').onclick=async()=>{
  const s=reviewState, button=rq('#review-confirm');button.disabled=true;rq('#review-error').textContent='';
  try{
    if(!s.plan){
      rq('#review-content').querySelectorAll('[data-edit]').forEach(x=>s.edits[x.dataset.edit]=x.value);
      await requestPlan();return;
    }
    if(s.plan.entries.some(e=>e.state==='conflict')){
      for(const select of rq('#review-content').querySelectorAll('[data-target]')){
        const text=rq('#review-content').querySelector('[data-manual="'+select.dataset.target+'"]').value;
        if(!select.value||!text.trim())throw new Error('Выберите место и заполните итоговый текст для каждой конфликтной части.');
        s.manual[select.dataset.target]={block_id:select.value,text};
      }
      await requestPlan();return;
    }
    await api('/api/researcher/runs/'+s.run+'/decision',{decision:'accept',finding:s.finding,parts:s.parts,
      edits:s.edits,manual:s.manual,revisions:s.plan.revisions});
    rq('#research-review').close();await showReport(s.run);await loadHistory();
  }catch(e){rq('#review-error').textContent=e.message;}
  finally{button.disabled=false;}
};
rq('#research-report').addEventListener('click',async e=>{
  const resume=e.target.closest('[data-resume]');
  if(resume){
    resume.disabled=true;
    try{
      const r=await api('/api/researcher/runs/'+resume.dataset.resume+'/resume',{});
      await loadHistory();await showReport(r.id);
    }catch(err){reportError(err.message);resume.disabled=false;}
    return;
  }
  const button=e.target.closest('[data-decision]');if(!button)return;
  const card=button.closest('[data-finding]'), ids=[...card.querySelectorAll('[data-part]:checked')].map(x=>x.dataset.part);
  try{
    if(!ids.length)throw new Error('Выберите части предложения.');
    const r=await api('/api/researcher/runs/'+activeReport), f=r.findings.find(x=>x.id===card.dataset.finding);
    if(!f)throw new Error('Находка недоступна.');
    if(button.dataset.decision==='reject'){
      await api('/api/researcher/runs/'+activeReport+'/decision',{decision:'reject',finding:f.id,parts:ids});
      await showReport(activeReport);
    }else await openReview(f,f.parts.filter(p=>ids.includes(p.id)),button.dataset.decision==='edit');
  }catch(err){reportError(err.message);}
});
rq('#research-history').addEventListener('click',async e=>{
  const b=e.target.closest('[data-run]');if(!b)return;
  try{await showReport(b.dataset.run);rq('#research-report').scrollIntoView({block:'start'});}
  catch(err){researchMessage(err.message);}
});
rq('#research-form').addEventListener('input',updateResearchForm);
rq('#research-form').addEventListener('change',updateResearchForm);
rq('#research-form').onsubmit=async e=>{
  e.preventDefault();if(rq('#research-start').disabled)return;
  rq('#research-start').disabled=true;researchMessage('Запуск проверки…',false);
  try{
    const r=await api('/api/researcher/runs',{mode:rq('#research-mode').value,scope:rq('#research-scope').value,
      topics:selectedTopics(),lecture:rq('#research-lecture').value,model:rq('#research-model').value,
      days:Number(rq('#research-days').value),budget:Number(rq('#research-budget').value)});
    rq('#research-model').value='';researchMessage('Проверка запущена.',false);
    await loadHistory();await showReport(r.id);
  }catch(err){researchMessage(err.message);}
  finally{updateResearchForm();}
};
Promise.all([loadResearchConfig(),loadHistory()]).catch(e=>researchMessage(e.message));
