(() => {
  const practice = location.pathname === '/practice';
  const blocks = practice ? ['basic','advanced'] : ['questions','test'];
  const $ = id => document.getElementById(id);
  const scopeEl = $('assessment-scope');
  let config, scope, lists = {}, prefs = {}, opened = null, dirty = false, timer, busy = new Set();
  const practiceEditor=practice?window.PracticeEditor({draft:()=>opened,changed:markDirty,
    openCompletion:()=>run(openCompletion),moveTeacher:i=>run(()=>moveTeacher(i)),
    variantChanged:()=>{const panel=$('practice-completion');if(!panel.hidden){
      if(panel.dataset.mode==='setup')showCompletionPanel();else panel.hidden=true;
    }}}):null;
  let ruleEdits={}, ruleDraft=null, practiceModelId='', completionRef=null;
  function markDirty() {
    dirty=true;
    if(opened)opened._dirty=true;
    practiceEditor?.invalidate();
    practiceEditor?.updateSummary();
  }
  const expanded = new Set();
  const labels = {running:'Выполняется', pending:'Черновик', approved:'Утверждено', rejected:'Отклонено', error:'Ошибка'};
  const files = {
    questions:[['questions.docx','Вопросы для студентов'],['teacher.docx','Ориентиры преподавателя']],
    test:[['h5p.json','Контрольные точки H5P'],['final.docx','Итоговый тест для студентов'],['teacher.docx','Ключ преподавателя']],
    basic:[], advanced:[]
  };
  for (const b of ['basic','advanced']) files[b] = [['task.docx','Задание'],['sources.docx','Исходные материалы'],
    ['submission.docx','Шаблон сдачи'],['rubric.docx','Критерии'],['student.zip','Студенческий ZIP'],['teacher.docx','Ключ преподавателя']];
  function node(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function button(text, fn, cls='btn') {
    const n = node('button', text, cls); n.type = 'button'; n.onclick = () => run(fn); return n;
  }
  function option(select, value, text) {
    const n = node('option', text); n.value = value; select.append(n);
  }
  function status(text, error=false, target='assessment-status') {
    $(target).textContent = text; $(target).classList.toggle('assessment-error', error);
  }
  async function run(fn) { try { await fn(); } catch (e) { status(e.message, true, opened ? 'draft-status' : 'assessment-status'); } }
  const base = (b, s=scope) => '/api/assessment/blocks/'+b+'/'+s;
  const draftUrl = id => '/api/assessment/drafts/'+id;
  function downloads(id, block, attachments=[]) {
    const area = node('div', undefined, 'file-links');
    for (const [file, name] of [...files[block],...attachments.map(n=>[n,n]),['material.json','Полные данные JSON']]) {
      const a = node('a', name, 'btn compact'); a.href = draftUrl(id)+'/files/'+file; area.append(a);
    }
    return area;
  }
  function contextSummary(c) {
    const box = node('div', undefined, 'context-summary');
    box.append(node('p', 'Материалы: '+c.lectures.map(l=>l.number+' · '+l.title).join('; ')));
    if (practice) box.append(node('p', 'Практика: '+(c.hours.practice ?? 'не указано')+' ак. ч. · Самостоятельная работа: '+(c.hours.independent ?? 'не указано')+' ак. ч.'));
    if (c.topic_hours) box.append(node('p','Общий объём темы: '+(c.topic_hours.practice??'не указано')+' / '+(c.topic_hours.independent??'не указано')+' ак. ч.'));
    else if (c.points.length) box.append(node('p', 'Контрольных точек H5P: '+c.points.length));
    box.append(node('p', 'Фрагментов карты и теории: '+c.fragments.length));
    for (const w of c.warnings) box.append(node('p', w, 'assessment-warning'));
    return box;
  }
  async function loadScope() {
    scope = scopeEl.value; lists = {}; prefs = {};
    const binding=$('assessment-binding'); binding.replaceChildren();
    if (scope.startsWith('unbound-')) {
      binding.append(node('p',config.practice.by_lecture[scope.slice(8)].message,'assessment-warning'));
      $('assessment-cards').replaceChildren(); return;
    }
    if (practice) {
      const active=config.practice.scopes.find(s=>s.id===scope);
      if (active) binding.append(node('p','Привязка: '+active.label));
      const currentLectures=active?.lectures || [];
      for (const legacy of config.legacy_scopes.filter(s=>s.id!==scope && s.lectures.some(l=>currentLectures.includes(l)))) {
        const a=node('a',legacy.label,'btn compact'); a.href='/practice?scope='+legacy.id; binding.append(a);
      }
      if (config.legacy_scopes.some(s=>s.id===scope))
        binding.append(node('p','Прежний комплект доступен для просмотра и редактирования. Новая генерация использует актуальную привязку.','assessment-warning'));
    }
    for (const b of blocks) {
      lists[b] = await api(base(b));
      prefs[b] = {...lists[b].preferences};
    }
    renderCards(); schedulePoll();
  }
  async function refresh() {
    const s = scope;
    const values = await Promise.all(blocks.map(b=>api(base(b,s))));
    if (scope !== s) return;
    blocks.forEach((b,i)=>lists[b]=values[i]);
    renderCards(); schedulePoll();
  }
  function schedulePoll() {
    clearTimeout(timer);
    if (blocks.some(b=>lists[b]?.drafts.some(d=>d.status==='running')))
      timer = setTimeout(()=>run(refresh),1500);
  }
  async function savePrefs(b, s=scope) {
    await api(base(b,s)+'/preferences', {...prefs[b]});
  }
  function renderCards() {
    const root = $('assessment-cards'); root.replaceChildren();
    for (const b of blocks) {
      const data = lists[b], card = node('section',undefined,'assessment-card'); card.dataset.block=b;
      const header = node('div',undefined,'card-heading');
      header.append(node('h2',config.blocks[b]));
      const approved = data.approved;
      header.append(node('span', approved ? 'Есть утверждённый материал' : 'Нет утверждённого материала','assessment-badge'));
      card.append(header);
      if (b==='test' && !data.context.points.length)
        card.append(node('p','В карте этой лекции нет контрольных точек H5P. Доступен итоговый тест.','assessment-warning'));
      if (approved) {
        card.append(button('Открыть утверждённый материал',()=>openDraft(approved.draft_id)));
        card.append(downloads(approved.draft_id,b));
      }
      const form = node('div',undefined,'creation-form'); form.hidden=!expanded.has(b);
      const legacy=practice && config.legacy_scopes.some(s=>s.id===scope);
      const create = button(data.drafts.length?'Создать заново':'Создать',()=>{
        form.hidden=!form.hidden; if(form.hidden) expanded.delete(b); else expanded.add(b);
      },'btn primary');
      if (legacy) {
        // Existing drafts remain available without offering generation on an obsolete scope.
      } else if (data.drafts.length) {
        const more=node('details',undefined,'card-more'); more.append(node('summary','Дополнительные действия'),create); header.append(more);
      } else header.append(create);
      const modelLabel=node('label','Модель ИИ'), select=node('select');
      option(select,'','Выберите подключение');
      for (const m of config.models) option(select,m.id,m.label+' · '+m.model);
      select.value=prefs[b].model || '';
      modelLabel.append(select); form.append(modelLabel);
      const notesLabel=node('label','Уточнения преподавателя'), notes=node('textarea');
      notes.rows=5; notes.value=prefs[b].prompt || ''; notes.maxLength=8000;
      notesLabel.append(notes); form.append(notesLabel, contextSummary(data.context));
      const message=node('p','', 'form-message'); message.setAttribute('role','status');
      const remember=()=>{prefs[b]={model:select.value,prompt:notes.value};};
      select.onchange=remember; notes.oninput=remember;
      select.onblur=notes.onblur=()=>run(()=>savePrefs(b));
      const actions=node('div',undefined,'draft-actions');
      const submit=button('Сгенерировать черновик',async()=>{
        if (!select.value) { message.textContent='Выберите модель ИИ.'; return; }
        if (busy.has(b)) return;
        busy.add(b); submit.disabled=true; message.textContent='Запуск…';
        try {
          remember(); await api(base(b)+'/create',prefs[b]);
          expanded.delete(b); status('Генерация запущена'); await refresh();
        } finally { busy.delete(b); submit.disabled=false; }
      },'btn primary');
      submit.disabled=data.drafts.some(d=>d.status==='running');
      actions.append(submit,button('Создать вручную',async()=>{
        remember(); const d=await api(base(b)+'/manual',prefs[b]); await refresh(); await openDraft(d.id);
      }));
      form.append(actions,message); card.append(form);
      if (data.drafts.length) {
        const history=node('div',undefined,'draft-history'); history.append(node('h3','Черновики и версии'));
        for (const d of data.drafts) {
          const row=node('div',undefined,'history-row');
          row.append(node('span',labels[d.status]+' · '+new Date(d.updated).toLocaleString('ru-RU')));
          if (d.status==='running') {
            const seconds=Math.max(0,Math.floor((Date.now()-Date.parse(d.created))/1000));
            const p=d.progress||{};
            row.append(node('span',p.characters
              ? 'Получено символов · '+p.characters+' · '+seconds+' с'
              : p.chunks ? 'Получено частей ответа · '+p.chunks+' · '+seconds+' с'
              : 'Ожидание ответа модели · '+seconds+' с','running'));
          }
          if (d.error) row.append(node('span',d.error,'assessment-error'));
          if (d.review_note) row.append(node('span','Требует проверки · '+d.review_note,'assessment-warning'));
          if (d.status!=='running') row.append(button('Открыть',()=>openDraft(d.id),'btn compact'));
          history.append(row);
        }
        card.append(history);
      }
      root.append(card);
    }
  }
  function makeDefault(spec) {
    if (spec.kind==='object') return Object.fromEntries(Object.entries(spec.fields).map(([k,v])=>[k,makeDefault(v)]));
    if (spec.kind==='list') return [];
    if (spec.kind==='int') return 0;
    if (spec.kind==='bool') return true;
    if (spec.kind==='select') return spec.choices[0];
    if (spec.kind==='hidden') return spec.label==='Временная метка' ? null : '';
    return '';
  }
  function fieldEditor(spec, value, set, path, locked) {
    if (spec.kind==='hidden') return node('span');
    if (spec.kind==='object') {
      const group=node('div',undefined,'field-group');
      if (value.id) group.append(node('small','ID · '+value.id,'assessment-muted'));
      if (/^test\.h5p\.\d+$/.test(path))
        group.append(node('p','H5P · '+value.lecture+' · '+value.point_id,'assessment-muted'));
      if (/^test\.final\.\d+$/.test(path)) group.append(node('p','Итоговый тест','assessment-muted'));
      for (const [key,child] of Object.entries(spec.fields)) {
        if (child.kind==='hidden') continue;
        const fixed = /^test\.h5p\.\d+\.(type|block)$/.test(path+'.'+key);
        group.append(fieldEditor(child,value[key],v=>{value[key]=v;dirty=true;},path+'.'+key,locked || fixed));
      }
      return group;
    }
    if (spec.kind==='list') {
      const group=node('fieldset',undefined,'list-group'); group.append(node('legend',spec.label));
      const fixed=path.endsWith('.h5p');
      value.forEach((item,i)=>{
        const box=node('details',undefined,'list-item'); box.open=i===0;
        box.append(node('summary',spec.item.kind==='object' ? spec.item.label+' '+(i+1) : 'Элемент '+(i+1)));
        box.append(fieldEditor(spec.item,item,v=>{value[i]=v;dirty=true;},path+'.'+i,locked));
        if (!locked && !fixed) box.append(button('Удалить',()=>{value.splice(i,1);dirty=true;renderFields();},'btn compact'));
        group.append(box);
      });
      if (!locked && !fixed) group.append(button('Добавить',()=>{value.push(makeDefault(spec.item));dirty=true;renderFields();},'btn compact'));
      return group;
    }
    const label=node('label',spec.label), kind=spec.kind;
    let input;
    if (kind==='ref' || kind==='slide' || kind==='select') {
      input=node('select');
      if (kind==='select') spec.choices.forEach(x=>option(input,x,x));
      else if (kind==='ref') {
        option(input,'','Выберите фрагмент');
        for (const f of opened.metadata.context.fragments) option(input,f.id,f.section+' · '+(f.preview||'').slice(0,100));
      } else {
        option(input,'','Выбрать вручную позже');
        for (const s of opened.metadata.context.slides) option(input,s.id,s.title);
      }
      input.value=value || '';
    } else if (kind==='long') { input=node('textarea'); input.rows=4; input.value=value || ''; }
    else { input=node('input'); input.type=kind==='int'?'number':kind==='bool'?'checkbox':'text';
      if (kind==='bool') input.checked=value; else input.value=value ?? ''; }
    input.disabled=locked; input.dataset.field=path;
    input.oninput=()=>set(kind==='bool'?input.checked:kind==='int'?Number(input.value):kind==='time'?(input.value||null):input.value);
    label.append(input);
    if (kind==='ref' && !value) label.append(node('small','Выберите фрагмент из материалов лекции.','assessment-warning'));
    if (kind==='slide' && !value) label.append(node('small','Слайд нужно выбрать вручную.','assessment-warning'));
    return label;
  }
  function renderFields() {
    const area=$('draft-fields'); area.replaceChildren();
    $('practice-editor').hidden=!practice || !opened?.content;
    area.hidden=practice && !!opened?.content;
    if (!opened?.content) return;
    if(practice){practiceEditor.render();return;}
    area.append(fieldEditor(config.specs[opened.block],opened.content,()=>{dirty=true;},opened.block,opened.status!=='pending'));
  }
  async function openDraft(id) {
    if (!(await leaveEditor())) return;
    if(opened?.id!==id)practiceEditor?.reset();
    opened=await api(draftUrl(id)); dirty=false;
    $('draft-panel').hidden=false; renderDraft();
    $('draft-panel').scrollIntoView({block:'start',behavior:'smooth'});
  }
  function renderDraft() {
    const d=opened;
    $('draft-title').textContent=config.blocks[d.block]+' · '+d.scope.replace('_','.');
    const m=d.metadata, u=m.usage||{};
    $('draft-meta').textContent=labels[d.status]+' · версия '+d.revision+' · '+(m.model?.model||'Ручное редактирование')+
      ' · токены '+(u.prompt_tokens??'—')+' / '+(u.completion_tokens??'—')+(d.error?' · '+d.error:'');
    const f=$('draft-files'); f.replaceChildren();
    if (!practice && d.content && !d.validation_error) {
      f.append(downloads(d.id,d.block,d.attachments||[]));
      for (const file of d.variant_files||[]) {
        const a=node('a',file,'btn compact'); a.href=draftUrl(d.id)+'/files/'+file; f.append(a);
      }
      if (d.teacher_archive) {
        const a=node('a','Архив материалов преподавателя','btn compact');
        a.href=draftUrl(d.id)+'/files/teacher-materials.zip'; f.append(a);
      }
    }
    const editable=d.status==='pending' && !!d.content;
    for (const id of ['draft-save','draft-approve','draft-reject']) $(id).hidden=!editable;
    $('draft-fork').hidden=editable || d.status==='running';
    status(d.status==='pending' && d.validation_error ? 'Черновик требует заполнения · '+d.validation_error : '',
      d.status==='pending' && !!d.validation_error,'draft-status'); renderFields(); renderPractice();
  }
  function isTeacherVariant(name) {
    return /^\s*(преподавательские материалы|материалы преподавателя|ключ(?:и)? преподавателя)\s*$/i.test(name);
  }
  function renderPractice() {
    const area=$('practice-diagnostics'), panel=$('practice-completion');
    area.replaceChildren(); panel.replaceChildren(); panel.hidden=true;
    if (!practice || !opened?.content) return;
    if (opened.quality_notes?.length) {
      const details=node('details'), list=node('ul');details.append(node('summary','Рекомендации к правилам выдачи'));
      details.append(node('p','Автоматическая проверка формулировок правил. Рекомендации не блокируют дополнение.'));
      opened.quality_notes.forEach(x=>list.append(node('li',x)));
      details.append(list);area.append(details);
    }
    if (opened.status!=='pending') return;
    const show=button('Дополнить черновик',openCompletion);
    area.append(show);
    if (opened.completion_job) showCompletionJob(opened.completion_job).catch(e=>status(e.message,true,'draft-status'));
    else if(opened.rules_job) showRulesJob(opened.rules_job).catch(e=>status(e.message,true,'draft-status'));
  }
  function openCompletion() {
    if(dirty){status('Сначала сохраните ручные изменения.',true,'draft-status');return;}
    if(ruleDraft!==opened.id){
      ruleDraft=opened.id;ruleEdits={};completionRef=null;
      practiceModelId=config.models.some(m=>m.id===opened.metadata.model?.id)?opened.metadata.model.id:'';
    }
    if(completionRef?.draft===opened.id && completionRef.variant===practiceEditor.selectedVariant() &&
       completionRef.revision===opened.revision)return showCompletionJob(completionRef.id);
    showCompletionPanel();
  }
  async function moveTeacher(i) {
    if(dirty){status('Сначала сохраните изменения.',true,'draft-status');return;}
    if(!confirm('Перенести раздел в материалы преподавателя? Исходная версия сохранится.'))return;
    opened=await api(draftUrl(opened.id)+'/move-teacher',{revision:opened.revision,variant:i});
    renderDraft();await refresh();status('Раздел перенесён',false,'draft-status');
  }
  function showCompletionPanel() {
    const panel=$('practice-completion'); panel.dataset.mode='setup'; panel.hidden=false; panel.replaceChildren();
    const index=practiceEditor.selectedVariant(), v=opened.content.variants[index];
    if(!v || isTeacherVariant(v.name)){panel.append(node('p','Выберите студенческий вариант во вкладке «Варианты».'));return;}
    panel.append(node('h3','Дополнение · '+v.name));
    const model=node('select'), ml=node('label','Модель ИИ');
    option(model,'','Выберите модель');
    config.models.forEach(m=>option(model,m.id,m.label+' · '+m.model));
    model.value=practiceModelId || (config.models.some(m=>m.id===opened.metadata.model?.id)?opened.metadata.model.id:'');
    model.onchange=()=>{practiceModelId=model.value;}; ml.append(model); panel.append(ml);
    const approved=!!(opened.rules_approved?.[index] || opened.fill_existing?.[index]);
    const rules=node('div',undefined,'rule-review'), current=node('div'), proposed=node('div');
    current.append(node('h4','Действующие правила'));
    const list=node('ol');v.rules.forEach(r=>list.append(node('li',r)));current.append(list);
    proposed.append(node('h4','Правила для согласования'));
    if(ruleEdits[index]?.note)proposed.append(node('p',ruleEdits[index].note));
    const edit=node('textarea');edit.rows=7;
    edit.value=(ruleEdits[index]?.rules||v.rules).join('\n');
    edit.oninput=()=>{ruleEdits[index]={rules:edit.value.split('\n'),job:ruleEdits[index]?.job};};
    proposed.append(edit);rules.append(current,proposed);panel.append(rules);
    const checklist=node('details');checklist.append(node('summary','Что проверить в правилах'),
      node('p','Для службы находок проверьте условия совпадения, уточнения, отказа или передачи сотруднику и подтверждения принадлежности.'));
    panel.append(checklist);
    const all=node('label'), allBox=node('input');allBox.type='checkbox';
    all.append(allBox,document.createTextNode(' Предложить правила для всех студенческих вариантов'));
    panel.append(all);
    const students=opened.content.variants.map((x,i)=>({x,i})).filter(({x})=>!isTeacherVariant(x.name));
    const propose=button('Предложить правила',async()=>{
      if(!model.value){status('Выберите модель.',true,'draft-status');return;}
      if(dirty){status('Сначала сохраните изменения.',true,'draft-status');return;}
      propose.disabled=true;
      try {
        const job=await api(draftUrl(opened.id)+'/propose-rules',{revision:opened.revision,
          variants:allBox.checked?students.map(x=>x.i):[index],model:model.value});
        await showRulesJob(job.id);
      } finally {propose.disabled=false;}
    });
    const shared=[];
    const share=node('details');share.append(node('summary','Применить одинаковые правила к другим вариантам'));
    const same=students.every(({x})=>JSON.stringify(x.rules)===JSON.stringify(v.rules));
    if(same)panel.append(node('p','У вариантов одинаковые действующие правила. Можно согласовать их вместе.'));
    for(const {x,i} of students) {
      if(i===index || JSON.stringify(ruleEdits[i]?.rules||x.rules)!==JSON.stringify(ruleEdits[index]?.rules||v.rules))continue;
      const label=node('label'), box=node('input');box.type='checkbox';label.append(box,document.createTextNode(' '+x.name));
      share.append(label);shared.push({i,box});
    }
    panel.append(propose);
    if(shared.length)panel.append(share);
    const approve=button('Согласовать правила',async()=>{
      if(dirty){status('Сначала сохраните изменения.',true,'draft-status');return;}
      const values=edit.value.split('\n').map(s=>s.trim()).filter(Boolean);
      if(!values.length){status('Заполните правила.',true,'draft-status');return;}
      const indices=[index,...shared.filter(x=>x.box.checked).map(x=>x.i)];
      const job=ruleEdits[index]?.job;
      const usableJob=job && indices.every(i=>ruleEdits[i]?.job===job)?job:null;
      opened=await api(draftUrl(opened.id)+'/approve-rules',{revision:opened.revision,job:usableJob,
        rules:indices.map(i=>({index:i,rules:values}))});
      ruleEdits={};renderDraft();await refresh();showCompletionPanel();status('Правила согласованы',false,'draft-status');
    },'btn primary');
    panel.append(approve);
    panel.append(node('h4','Дополнение варианта'),node('p',practiceEditor.describe(index)));
    if(opened.fill_existing?.[index])panel.append(node('p','Будут предложены только недостающие резервные ответы и решения. Заявки и правила сохранятся.'));
    if(!approved)panel.append(node('p','Сначала согласуйте правила.','assessment-warning'));
    const submit=button('Запустить дополнение',async()=>{
      if(!model.value){status('Выберите модель.',true,'draft-status');return;}
      if(dirty){status('Сначала сохраните изменения.',true,'draft-status');return;}
      if(edit.value.split('\n').map(s=>s.trim()).filter(Boolean).join('\n')!==v.rules.join('\n')){
        status('Сначала согласуйте изменённые правила.',true,'draft-status');return;
      }
      submit.disabled=true;
      try {
        const job=await api(draftUrl(opened.id)+'/complete',{revision:opened.revision,variant:index,model:model.value});
        completionRef={id:job.id,draft:opened.id,variant:index,revision:opened.revision};
        await showCompletionJob(job.id);
      } finally {submit.disabled=!approved;}
    });
    submit.disabled=!approved;panel.append(submit);
    const additional=node('details');additional.append(node('summary','Дополнительные действия'));
    if (opened.guidance_suggestion) {
      additional.append(node('h4','Нейтральное описание работы с ИИ'),node('p',opened.guidance_suggestion));
      additional.append(button('Применить описание',async()=>{
        if (dirty) {status('Сначала сохраните изменения.',true,'draft-status');return;}
        if (!confirm('Заменить описание работы с ИИ показанным текстом? Предыдущая версия сохранится.')) return;
        opened=await api(draftUrl(opened.id)+'/neutral-guidance',{revision:opened.revision});
        renderDraft(); await refresh(); status('Описание сохранено',false,'draft-status');
      }));
    }
    opened.content.variants.forEach((v,i)=>{
      if (!isTeacherVariant(v.name)) return;
      additional.append(button('Перенести «'+v.name+'» в раздел преподавателя',async()=>{
        if (dirty) {status('Сначала сохраните изменения.',true,'draft-status');return;}
        if (!confirm('Перенести раздел «'+v.name+'» вместе с материалами в ключ преподавателя? Он исчезнет из студенческой выгрузки.')) return;
        opened=await api(draftUrl(opened.id)+'/move-teacher',{revision:opened.revision,variant:i});
        renderDraft(); await refresh(); status('Раздел перенесён',false,'draft-status');
      }));
    });
    for (const item of opened.legacy_materials||[]) {
      const name=opened.content.variants[item.variant].name;
      additional.append(node('p',name+' · старые таблицы или решения · '+item.names.join(', ')));
      additional.append(button('Перенести материалы · '+name,async()=>{
        if (dirty) {status('Сначала сохраните изменения.',true,'draft-status');return;}
        if (!confirm('Перенести перечисленные файлы в архив преподавателя? Исходная версия сохранится.')) return;
        opened=await api(draftUrl(opened.id)+'/move-materials',{revision:opened.revision,variant:item.variant});
        renderDraft(); await refresh(); status('Материалы перенесены',false,'draft-status');
      }));
    }
    if(additional.childElementCount>1)panel.append(additional);
  }
  async function showRulesJob(id) {
    const draftId=opened.id, job=await api('/api/assessment/rule-proposals/'+id);
    if(opened?.id!==draftId)return;
    const panel=$('practice-completion');panel.dataset.mode='rules';panel.hidden=false;
    if(job.status==='running'){
      panel.replaceChildren(node('p','Модель готовит правила…'));
      setTimeout(()=>{if(opened?.id===draftId && !panel.hidden && panel.dataset.mode==='rules')run(()=>showRulesJob(id));},1500);return;
    }
    if(job.status==='error'){panel.replaceChildren(node('p',job.error,'assessment-error'),button('Вернуться',openCompletion));return;}
    if(job.status!=='ready' || job.revision!==opened.revision)return;
    if(!job.indices.includes(practiceEditor.selectedVariant()))practiceEditor.selectVariant(job.indices[0]);
    ruleDraft=draftId;
    for(const v of job.result.variants)ruleEdits[v.index]={rules:v.rules,job:id,note:v.note};
    showCompletionPanel();
  }
  async function showCompletionJob(id) {
    const draftId=opened.id, panel=$('practice-completion');
    const job=await api('/api/assessment/completions/'+id);
    if (opened?.id!==draftId) return;
    panel.dataset.mode='completion';panel.hidden=false; panel.replaceChildren(node('h3','Предложение дополнения'));
    if (job.status==='running') {
      panel.append(node('p','Модель дополняет вариант…'));
      setTimeout(()=>{if(opened?.id===draftId && !panel.hidden && panel.dataset.mode==='completion') run(()=>showCompletionJob(id));},1500); return;
    }
    if (job.status==='error') {panel.append(node('p',job.error,'assessment-error'));return;}
    if (job.status!=='ready') {panel.hidden=true;return;}
    if(practiceEditor.selectedVariant()!==job.variant)practiceEditor.selectVariant(job.variant);
    const r=job.result, preview=r.preview;
    panel.append(node('p','Вариант · '+(opened.content.variants[job.variant]?.name||job.variant+1)));
    if(!preview){panel.append(node('p','Старое предложение. Создайте новое дополнение.','assessment-warning'));return;}
    const table=node('table',undefined,'practice-table'), head=node('tr'), thead=node('thead');
    for(const text of ['Заявка','Резервный ответ ИИ','Решение','Основание'])head.append(node('th',text));
    thead.append(head);table.append(thead);const body=node('tbody');
    const changeBoxes=[];
    for(const row of preview.rows) {
      const tr=node('tr'), cells=[node('td','№ '+row.id+' · '+row.request+' · '+row.found_item),
        node('td',row.ai||'—'),node('td',row.decision||'—'),node('td',row.reason||'—')];
      if(row.added_case)cells[0].append(node('small','Добавлено','assessment-muted'));
      if(row.added_ai)cells[1].append(node('small','Добавлено','assessment-muted'));
      if(row.added_key){cells[2].append(node('small','Добавлено','assessment-muted'));cells[3].append(node('small','Добавлено','assessment-muted'));}
      preview.changes.forEach((change,i)=>{
        if(change.case_id!==row.id)return;
        const col={request:0,found_item:0,ai_text:1,decision:2,reason:3}[change.kind];
        const label=node('label'), box=node('input');box.type='checkbox';box.checked=change.fill;
        changeBoxes[i]=box;
        const names={request:'текст заявки',found_item:'предмет',ai_text:'ответ ИИ',decision:'решение',reason:'основание'};
        label.append(box,document.createTextNode(' Принять правку · '+names[change.kind]));
        cells[col].append(label,node('p','Было · '+(change.before||'пусто')),node('p','Предложено · '+change.value),
          node('small',change.reason));
      });
      tr.append(...cells);body.append(tr);
    }
    table.append(body);panel.append(table);
    if(preview.warnings.length){const list=node('ul');preview.warnings.forEach(w=>list.append(node('li',w)));panel.append(list);}
    const remaining=preview.remaining, labels={cases:'заявки',new_cases:'новые случаи',ai_responses:'ответы ИИ',answers:'решения',repairs:'поля для исправления'};
    const missing=Object.entries(remaining).filter(([,v])=>v.length).map(([k,v])=>
      labels[k]+' · '+v.map(x=>typeof x==='string'?x:(x.case_id+' ('+(x.kind==='reason'?'основание':x.kind==='decision'?'решение':'ответ ИИ')+')')).join(', '));
    panel.append(node('p',missing.length?'После дополнения останется проверить · '+missing.join('; '):'Все требуемые записи подготовлены.'));
    const stale=job.revision!==opened.revision;
    const usable=['cases','new_cases','ai_responses','answers','rules','changes'].some(k=>r.additions?.[k]?.length);
    if(!usable)panel.append(node('p','Модель не предложила пригодных дополнений. Черновик остался без изменений. Повторите запуск.','assessment-warning'));
    if (stale) panel.append(node('p','Черновик изменился. Предложение устарело.','assessment-error'));
    const apply=button('Применить дополнения',async()=>{
      if (dirty) {status('Сначала сохраните изменения.',true,'draft-status');return;}
      const changes=changeBoxes.flatMap((box,i)=>box?.checked?[i]:[]);
      opened=await api('/api/assessment/completions/'+id+'/apply',{changes});
      renderDraft(); await refresh(); status('Дополнения сохранены',false,'draft-status');
    },'btn primary'); apply.disabled=stale || !usable;
    panel.append(apply,button('К настройке',()=>{completionRef=null;showCompletionPanel();}),button('Отклонить предложение',async()=>{
      await api('/api/assessment/completions/'+id+'/discard',{}); renderDraft();
    }));
  }
  async function saveDraft() {
    const result=await api(draftUrl(opened.id)+'/save',{revision:opened.revision,content:opened.content});
    opened=result;dirty=false;renderDraft();
    status(opened.validation_error?'Черновик сохранён · '+opened.validation_error:'Черновик сохранён',!!opened.validation_error,'draft-status');
    await refresh();
  }
  async function leaveEditor() {
    if(!dirty)return true;
    const dialog=node('dialog',undefined,'leave-dialog');
    dialog.append(node('h3','Есть несохранённые изменения'),node('p','Сохранить правки перед выходом?'));
    const actions=node('div',undefined,'draft-actions');dialog.append(actions);document.body.append(dialog);
    const choice=await new Promise(resolve=>{
      const pick=v=>{dialog.close();resolve(v);};
      for(const [label,value] of [['Сохранить и выйти','save'],['Вернуться к редактированию','return'],['Выйти без сохранения','discard']]){
        const b=node('button',label,'btn');b.type='button';b.onclick=()=>pick(value);actions.append(b);
      }
      dialog.oncancel=e=>{e.preventDefault();pick('return');};dialog.showModal();
    });
    dialog.remove();
    if(choice==='save'){await saveDraft();return true;}
    return choice==='discard';
  }
  $('draft-close').onclick=()=>run(async()=>{
    if (!(await leaveEditor())) return;
    opened=null; dirty=false; $('draft-panel').hidden=true;
  });
  $('draft-save').onclick=()=>run(async()=>{
    await saveDraft();
  });
  for (const [id,action] of [['draft-approve','approve'],['draft-reject','reject']]) {
    $(id).onclick=()=>run(async()=>{
      if (dirty) {status('Сначала сохраните изменения.',true,'draft-status');return;}
      opened=await api(draftUrl(opened.id)+'/'+action,{revision:opened.revision});
      renderDraft(); status(action==='approve'?'Материал утверждён':'Черновик отклонён',false,'draft-status'); await refresh();
    });
  }
  $('draft-fork').onclick=()=>run(async()=>{
    const d=await api(draftUrl(opened.id)+'/fork',{}); await openDraft(d.id); await refresh();
  });
  window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
  document.addEventListener('click',e=>{
    const a=e.target.closest('a[href]');
    if(!dirty || !a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey ||
       a.target || a.hasAttribute('download'))return;
    const url=new URL(a.href,location.href);
    if(url.origin!==location.origin || url.pathname.startsWith('/api/') ||
       (url.pathname===location.pathname && url.search===location.search && url.hash))return;
    e.preventDefault();
    run(async()=>{if(await leaveEditor()){dirty=false;location.assign(url.href);}});
  });
  run(async()=>{
    config=await api('/api/assessment/config');
    $('assessment-title').textContent=practice?'Практика':'Контроль';
    $('assessment-intro').textContent=practice?'Два альтернативных маршрута практической работы по теме.':'Вопросы для самопроверки, контрольные точки H5P и итоговый тест по лекции.';
    $('scope-label').textContent=practice?'Комплект практики':'Лекция';
    if (practice) {
      config.practice.scopes.forEach(s=>option(scopeEl,s.id,s.label));
      config.legacy_scopes.forEach(s=>option(scopeEl,s.id,s.label));
    }
    else config.lectures.forEach(l=>option(scopeEl,l.id,l.number+' · '+l.title));
    const query=new URLSearchParams(location.search);
    let selected=query.get('scope');
    if (practice && query.has('lecture')) {
      const lid=query.get('lecture'), binding=config.practice.by_lecture[lid];
      if (binding) {
        selected=binding.scope;
        if (!selected) {selected='unbound-'+lid;option(scopeEl,selected,'Привязка требует уточнения');}
      }
    }
    if (selected && [...scopeEl.options].some(o=>o.value===selected)) scopeEl.value=selected;
    scopeEl.onchange=()=>run(async()=>{
      const next=scopeEl.value;
      try {if (!(await leaveEditor())) {scopeEl.value=scope;return;}}
      catch(e){scopeEl.value=scope;throw e;}
      scopeEl.value=next;
      history.replaceState(null,'','/'+(practice?'practice':'control')+'?scope='+encodeURIComponent(scopeEl.value));
      opened=null;dirty=false;expanded.clear();$('draft-panel').hidden=true; await loadScope();
    });
    await loadScope();
  });
})();
