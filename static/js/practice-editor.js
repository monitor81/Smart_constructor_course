/* Practice editing uses the draft object in memory. Navigation never reloads it. */
window.PracticeEditor = function({draft, changed, openCompletion, moveTeacher, variantChanged}) {
  const root=document.getElementById('practice-editor');
  let tab='task', variant=0, selected=null, liveChecks=null, checkTimer, checkSequence=0;
  const tabs=[['task','Задание'],['variants','Варианты'],['grading','Оценивание'],['student','Комплект студента']];
  const el=(tag,text,cls)=>{const n=document.createElement(tag); if(text!==undefined)n.textContent=text; if(cls)n.className=cls; return n;};
  const btn=(text,fn,cls='btn compact')=>{const n=el('button',text,cls); n.type='button'; n.onclick=fn; return n;};
  const data=()=>draft().content;
  const req=()=>draft().practice_requirements||{};
  const variants=()=>data().variants;
  const teacherName=n=>/^\s*(преподавательские материалы|материалы преподавателя|ключ(?:и)? преподавателя)\s*$/i.test(n||'');
  const uniqueVariant=i=>variants().filter(v=>v.name===variants()[i].name).length===1 && !teacherName(variants()[i].name);
  const keyFor=i=>{const keys=data().teacher_keys.filter(k=>k.variant===variants()[i].name);return uniqueVariant(i)&&keys.length===1?keys[0]:null;};
  const allCases=v=>[...v.cases,...v.new_cases];
  const linked=(rows,id,known)=>known.filter(x=>x.id===id).length===1 && rows.filter(x=>x.case_id===id).length===1
    ? rows.find(x=>x.case_id===id) : null;
  const filled=x=>!!x && !!String(x.request||'').trim() && !!String(x.found_item||'').trim();
  const answerFilled=x=>!!x && !!String(x.decision||'').trim() && !!String(x.reason||'').trim();
  const checks=()=>draft()._dirty?liveChecks:draft().practice_readiness;
  function readiness(i) {
    const check=checks()?.[i];if(!check)return 'Пересчёт готовности…';
    const n=check.counts, parts=['заявки '+n.cases+'/'+check.expected];
    if(check.reserve_per_case) parts.push('резервные ответы '+n.ai+'/'+check.expected);
    if(check.expected_new!=null) parts.push('новые случаи '+n.new_cases+'/'+check.expected_new);
    parts.push('ключ '+n.keys+'/'+check.expected_keys);
    return parts.join(' · ');
  }
  function missing(i) {
    const v=variants()[i], out=[...(checks()?.[i]?.issues||[])];
    if(teacherName(v.name)) return ['Раздел преподавателя'];
    if(unlinkedRows(i).length) out.push('Записи без однозначной связи '+unlinkedRows(i).length);
    return out;
  }
  function invalidate() {
    liveChecks=null;const seq=++checkSequence;clearTimeout(checkTimer);
    checkTimer=setTimeout(async()=>{
      const d=draft();if(!d?._dirty)return;
      try {
        const result=await api('/api/assessment/drafts/'+d.id+'/readiness',{revision:d.revision,content:d.content});
        if(seq!==checkSequence || draft()!==d || !d._dirty)return;
        liveChecks=result;updateSummary();
      } catch(e) {if(seq===checkSequence){liveChecks=null;updateSummary();}}
    },250);
  }
  function describe(i) {
    const issues=missing(i);
    return readiness(i)+(issues.length?' · Осталось: '+issues.join('; '):' · Все требуемые записи заполнены');
  }
  function unlinkedRows(i) {
    const v=variants()[i], k=keyFor(i), cases=allCases(v);
    return [...v.ai_responses.filter(a=>!linked(v.ai_responses,a.case_id,v.cases)).map(a=>({type:'ai',row:a})),
      ...(k?.answers||[]).filter(a=>!linked(k.answers,a.case_id,cases)).map(a=>({type:'key',row:a}))];
  }
  function mark(){changed(); updateSummary();}
  function input(parent,label,value,set,{long=false,locked=false}={}) {
    const l=el('label',label), n=el(long?'textarea':'input');
    if(long)n.rows=4; n.value=value??''; n.disabled=locked;
    n.oninput=()=>{set(n.value);mark();}; l.append(n); parent.append(l); return n;
  }
  function stringList(parent,label,arr,locked,onchange=()=>{}) {
    const box=el('fieldset',undefined,'list-group'); box.append(el('legend',label));
    arr.forEach((s,i)=>{
      const row=el('div',undefined,'practice-list-row');
      input(row,label+' '+(i+1),s,v=>{arr[i]=v;onchange();},{long:true,locked});
      if(!locked)row.append(btn('Удалить',()=>{arr.splice(i,1);onchange();mark();render();}));
      box.append(row);
    });
    if(!locked)box.append(btn('Добавить',()=>{arr.push('');onchange();mark();render();}));
    parent.append(box);
  }
  function locked(){return draft().status!=='pending';}
  function navigate(t,i=variant,c=null,notify=true) {
    const previous=variant;
    tab=t; variant=i; selected=c; render();
    if(notify && previous!==variant)variantChanged?.();
    if(t==='variants' && c)root.querySelector('.practice-case')?.scrollIntoView({block:'nearest'});
  }
  function reset(){tab='task';variant=0;selected=null;liveChecks=null;checkSequence++;clearTimeout(checkTimer);}
  function selectedVariant(){return variant;}
  function selectVariant(i){
    if(!variants()[i] || teacherName(variants()[i].name))return;
    navigate('variants',i,null,false);
  }
  function updateSummary() {
    const summary=root.querySelector('.practice-summary');
    if(!summary || !draft()?.content)return;
    summary.replaceChildren();
    const d=draft(), r=req(), title=d.metadata.context.lectures.map(l=>l.number+' · '+l.title).join('; ');
    summary.append(el('strong',title+' · '+(d.block==='basic'?'Базовый уровень':'Продвинутый уровень')),
      el('p',(d.status==='pending'?'Черновик':d.status==='approved'?'Утверждено':d.status)+' · '+
        (d._dirty?'Есть несохранённые изменения':'Все изменения сохранены'),'practice-save-state'));
    if(variants()[variant])summary.append(el('p',variants()[variant].name+' · '+readiness(variant)));
    const details=el('details');details.append(el('summary','Проверка ключей по заявкам'));
    variants().forEach((v,i)=>{
      if(teacherName(v.name)||!checks()?.[i])return;
      details.append(el('h4',v.name+' · '+readiness(i)));
      const list=el('ul');
      checks()[i].rows.forEach(r=>list.append(el('li','Заявка № '+r.id+' · '+(r.key_ok?'засчитано':r.key_reason))));
      details.append(list);
    });
    summary.append(details);
    root.querySelectorAll('select[aria-label="Выберите вариант"]').forEach(select=>{
      [...select.options].forEach(o=>{const v=variants()[Number(o.value)];if(v)o.textContent=v.name+' · '+readiness(Number(o.value));});
    });
    if(d.requirements_changed)summary.append(el('p','Требования карты изменились после создания черновика. Проверьте их перед утверждением.','assessment-warning'));
    const list=el('div',undefined,'practice-issues');
    variants().forEach((v,i)=>{
      if(teacherName(v.name))return;
      const issues=missing(i);
      if(!issues.length)return;
      list.append(btn(v.name+' · '+issues.join(' · '),()=>{
        const k=keyFor(i);
        let c=v.cases.find(x=>(r.reserve_per_case&&!linked(v.ai_responses,x.id,v.cases)?.text?.trim())||
          !answerFilled(linked(k?.answers||[],x.id,allCases(v))));
        const group=c?'cases':'new_cases';
        if(!c)c=v.new_cases.find(x=>!answerFilled(linked(k?.answers||[],x.id,allCases(v))));
        navigate('variants',i,c?{group,id:c.id,focus:!answerFilled(linked(k?.answers||[],c.id,allCases(v)))?'key':'ai'}:null);
        if(!c && unlinkedRows(i).length)root.querySelector('.practice-unlinked')?.scrollIntoView({block:'nearest'});
      },'practice-issue-link'));
    });
    if(list.childNodes.length)summary.append(el('small','Перейти к замечанию'),list);
  }
  function taskPane(p) {
    const d=data(), l=locked();
    for(const [k,name,long] of [['title','Название задания',false],['goal','Цель',true],['context','Ситуация',true]])
      input(p,name,d[k],v=>d[k]=v,{long,locked:l});
    stringList(p,'Шаги выполнения',d.steps,l);
    for(const [k,name] of [['tool_guidance','Работа с ИИ и резервный вариант'],['submission','Результат и порядок сдачи'],
                           ['control_question','Индивидуальный вопрос']])
      input(p,name,d[k],v=>d[k]=v,{long:true,locked:l});
    const extra=el('details');extra.append(el('summary','Дополнительные сведения преподавателя'));
    input(extra,'Пример на другом наборе',d.example,v=>d.example=v,{long:true,locked:l});
    stringList(extra,'На согласование',d.assumptions,l);p.append(extra);
  }
  function freshId(v,group) {
    const used=new Set([...allCases(v).map(x=>x.id),...v.ai_responses.map(x=>x.case_id),
      ...(keyFor(variant)?.answers||[]).map(x=>x.case_id)]);
    let n=1, prefix=group==='new_cases'?'N':'';
    while(used.has(prefix+n))n++;
    return prefix+n;
  }
  function ensureKey(i) {
    let key=keyFor(i);
    if(!key) {
      if(!uniqueVariant(i)||data().teacher_keys.some(k=>k.variant===variants()[i].name))
        throw Error('Сначала устраните неоднозначность ключа.');
      key={variant:variants()[i].name,answers:[],solution:''}; data().teacher_keys.push(key);
    }
    return key;
  }
  function caseTable(p,v,group,title) {
    p.append(el('h3',title));
    const table=el('table',undefined,'practice-table'), head=el('tr');
    ['Номер','Обращение','Найденный предмет','Ответ ИИ','Ключ'].forEach(x=>head.append(el('th',x)));
    const thead=el('thead');thead.append(head);table.append(thead);
    const body=el('tbody'), k=keyFor(variant);
    v[group].forEach((c,i)=>{
      const row=el('tr'), cell=el('td');
      cell.append(btn('Заявка № '+c.id,()=>navigate('variants',variant,{group,id:c.id,index:i})));
      row.append(cell,el('td',(c.request||'').slice(0,100)),el('td',(c.found_item||'').slice(0,80)),
        el('td',group==='cases'?(linked(v.ai_responses,c.id,v.cases)?.text?.trim()?'Есть':'Нет'):'—'),
        el('td',answerFilled(linked(k?.answers||[],c.id,allCases(v)))?'Есть':'Нет'));body.append(row);
    });
    table.append(body);p.append(table);
    if(!locked())p.append(btn('Добавить заявку',()=>{
      const c={id:freshId(v,group),request:'',found_item:''};v[group].push(c);mark();
      navigate('variants',variant,{group,id:c.id});
    }));
  }
  function caseForm(p,v) {
    if(!selected)return;
    const c=selected.index==null?v[selected.group]?.find(x=>x.id===selected.id):v[selected.group]?.[selected.index];
    if(!c){selected=null;return;}
    const l=locked(), box=el('section',undefined,'practice-case');
    box.append(el('h3','Заявка № '+c.id));
    input(box,'Текст обращения',c.request,x=>c.request=x,{long:true,locked:l});
    input(box,'Описание найденного предмета',c.found_item,x=>c.found_item=x,{long:true,locked:l});
    if(selected.group==='cases') {
      const ai=linked(v.ai_responses,c.id,v.cases);
      if(ai)input(box,'Резервный ответ ИИ для сравнения',ai.text,x=>ai.text=x,{long:true,locked:l});
      else if(!l)box.append(btn('Добавить резервный ответ',()=>{
        if(v.ai_responses.some(a=>a.case_id===c.id))return;
        v.ai_responses.push({case_id:c.id,text:''});mark();render();
      }));
    }
    const k=keyFor(variant), answer=linked(k?.answers||[],c.id,allCases(v));
    const details=el('details');details.open=selected.focus==='key';details.append(el('summary','Решение преподавателя'));
    if(answer) {
      input(details,'Решение',answer.decision,x=>answer.decision=x,{long:true,locked:l});
      input(details,'Обоснование',answer.reason,x=>answer.reason=x,{long:true,locked:l});
    } else if(!l)details.append(btn('Добавить решение',()=>{
      try {const key=ensureKey(variant);if(key.answers.some(a=>a.case_id===c.id))return;
        key.answers.push({case_id:c.id,decision:'',reason:''});mark();render();}
      catch(e){alert(e.message);}
    }));
    box.append(details);
    if(!l && allCases(v).filter(x=>x.id===c.id).length>1)
      box.append(btn('Исправить повторный ID',()=>{
        if(!confirm('Назначить этой заявке новый ID? Ответы и ключи останутся для ручной сверки.'))return;
        c.id=freshId(v,selected.group);selected.id=c.id;mark();render();
      }));
    if(!l)box.append(btn('Удалить заявку',()=>{
      if(!confirm('Удалить заявку № '+c.id+'? Связанные ответы останутся для сверки.'))return;
      v[selected.group].splice(v[selected.group].indexOf(c),1);selected=null;mark();render();
    }));
    p.append(box);
  }
  function unlinkedPane(p,i) {
    const v=variants()[i], rows=unlinkedRows(i); if(!rows.length)return;
    const box=el('details',undefined,'practice-unlinked');box.open=true;box.append(el('summary','Записи для сверки без однозначной связи'));
    rows.forEach(({type,row})=>{
      const group=el('fieldset',undefined,'list-group');group.append(el('legend',type==='ai'?'Ответ ИИ':'Решение преподавателя'));
      group.append(el('small','Сохранённый ID · '+(row.case_id||'не указан')));
      if(type==='ai')input(group,'Ответ ИИ',row.text,x=>row.text=x,{long:true,locked:locked()});
      else for(const [k,label] of [['decision','Решение'],['reason','Обоснование']])
        input(group,label,row[k],x=>row[k]=x,{long:true,locked:locked()});
      if(!locked()) {
        const select=el('select');select.append(el('option','Выберите заявку'));select.firstChild.value='';
        const candidates=type==='ai'?v.cases:allCases(v), target=type==='ai'?v.ai_responses:keyFor(i)?.answers||[];
        candidates.filter(c=>!target.some(a=>a!==row&&a.case_id===c.id)).forEach(c=>{
          const o=el('option','Заявка № '+c.id);o.value=c.id;select.append(o);
        });
        group.append(select,btn('Связать с заявкой',()=>{if(!select.value)return;row.case_id=select.value;mark();render();}));
        group.append(btn('Удалить запись',()=>{if(!confirm('Удалить эту запись?'))return;
          target.splice(target.indexOf(row),1);mark();render();}));
      }
      box.append(group);
    });p.append(box);
  }
  function variantsPane(p) {
    const vs=variants(), l=locked();
    if(!vs.length){
      p.append(el('p','Нет вариантов.'));
      if(!l)p.append(btn('Добавить вариант',()=>{
        vs.push({name:'Вариант 1',rules:[],cases:[],new_cases:[],ai_responses:[],materials:[]});
        mark();navigate('variants',0);
      }));
      return;
    }
    const picker=el('select');picker.setAttribute('aria-label','Выберите вариант');
    vs.forEach((v,i)=>{if(teacherName(v.name))return;const o=el('option',v.name+' · '+readiness(i));o.value=String(i);picker.append(o);});
    if(teacherName(vs[variant]?.name)){variant=Number(picker.options[0]?.value||0);selected=null;}
    picker.value=String(variant);picker.onchange=()=>navigate('variants',Number(picker.value),null);
    p.append(picker);
    const v=vs[variant];
    if(teacherName(v.name))p.append(el('p','Это раздел преподавателя. Перенос доступен в дополнительных действиях дополнения.','assessment-warning'));
    input(p,'Название варианта',v.name,name=>{
      const key=keyFor(variant);if(key && !vs.some((x,i)=>i!==variant&&x.name===name))key.variant=name;
      v.name=name;
    },{locked:l});
    const same=vs.filter(x=>!teacherName(x.name)).every(x=>JSON.stringify(x.rules)===JSON.stringify(v.rules));
    p.append(el('h3',same?'Общие правила':'Правила выбранного варианта'));
    const rules=el('ol');v.rules.forEach(r=>rules.append(el('li',r)));p.append(rules);
    if(!l)p.append(btn('Согласовать правила',()=>openCompletion()));
    caseTable(p,v,'cases','Заявки');
    if(req().new_cases!=null || v.new_cases.length)caseTable(p,v,'new_cases','Новые случаи');
    caseForm(p,v);unlinkedPane(p,variant);
    const extra=el('details');extra.append(el('summary','Дополнительные материалы и действия'));
    v.materials.forEach((m,i)=>{
      const box=el('details');box.append(el('summary',m.title||'Материал '+(i+1)));
      input(box,'Название файла',m.title,x=>m.title=x,{locked:l});
      if(m.format==='csv')box.append(el('p','Таблицы заявок формируются из строк редактора.'));
      else input(box,'Содержимое материала',m.content,x=>m.content=x,{long:true,locked:l});
      if(!l)box.append(btn('Удалить материал',()=>{if(confirm('Удалить материал?')){v.materials.splice(i,1);mark();render();}}));
      extra.append(box);
    });
    if(!l) {
      extra.append(btn('Добавить вариант',()=>{
        let n=1;while(vs.some(x=>x.name==='Вариант '+n))n++;
        vs.push({name:'Вариант '+n,rules:[],cases:[],new_cases:[],ai_responses:[],materials:[]});
        mark();navigate('variants',vs.length-1);
      }),btn('Удалить вариант',()=>{
        if(!confirm('Удалить вариант? Его ключ останется для сверки в оценивании.'))return;
        vs.splice(variant,1);mark();navigate('variants',Math.max(0,variant-1));
      }));
    }
    p.append(extra);
  }
  function gradingPane(p) {
    const d=data(), l=locked();
    stringList(p,'Поля шаблона сдачи',d.submission_fields,l);
    p.append(el('h3','Критерии'));
    const table=el('table',undefined,'practice-table'), head=el('tr');
    ['Критерий','Баллы','Дескриптор','Индикатор',''].forEach(x=>head.append(el('th',x)));
    const thead=el('thead');thead.append(head);table.append(thead);
    const body=el('tbody');
    d.rubric.forEach((r,i)=>{
      const row=el('tr');
      for(const k of ['criterion','max_points','description','indicator']){
        const cell=el('td'), n=el(k==='description'?'textarea':'input');n.value=r[k];n.disabled=l;
        if(k==='max_points')n.type='number';
        n.oninput=()=>{r[k]=k==='max_points'?Number(n.value):n.value;mark();};cell.append(n);row.append(cell);
      }
      const actions=el('td');if(!l)actions.append(btn('Удалить',()=>{d.rubric.splice(i,1);mark();render();}));
      row.append(actions);body.append(row);
    });table.append(body);p.append(table);
    if(!l)p.append(btn('Добавить критерий',()=>{d.rubric.push({criterion:'',max_points:0,description:'',indicator:''});mark();render();}));
    p.append(el('h3','Ключ выбранного варианта'));
    const select=el('select');select.setAttribute('aria-label','Вариант ключа');
    variants().forEach((v,i)=>{if(teacherName(v.name))return;const o=el('option',v.name);o.value=i;select.append(o);});
    select.value=String(variant);select.onchange=()=>navigate('grading',Number(select.value));p.append(select);
    const key=variants()[variant]?keyFor(variant):null;
    if(key) {
      const box=el('details');box.append(el('summary','Открыть ключ преподавателя'));
      for(const a of key.answers) {
        const c=allCases(variants()[variant]).find(x=>x.id===a.case_id);
        const row=el('details');row.append(el('summary',c?'Заявка № '+c.id:'Запись без связи · '+a.case_id));
        input(row,'Решение',a.decision,x=>a.decision=x,{long:true,locked:l});
        input(row,'Обоснование',a.reason,x=>a.reason=x,{long:true,locked:l});box.append(row);
      }
      input(box,'Эталонное решение',key.solution,x=>key.solution=x,{long:true,locked:l});p.append(box);
    }
    const teacherSections=variants().filter(v=>teacherName(v.name));
    if(teacherSections.length) {
      const box=el('details');box.append(el('summary','Преподавательские материалы'));
      teacherSections.forEach(v=>{box.append(el('p',v.name));
        if(!l)box.append(btn('Перенести в раздел преподавателя',()=>moveTeacher(variants().indexOf(v))));});
      p.append(box);
    }
    if(!draft()._dirty && !draft().validation_error) {
      const a=el('a','Скачать ключ преподавателя','btn compact');
      a.href='/api/assessment/drafts/'+draft().id+'/files/teacher.docx';p.append(a);
      if(draft().teacher_archive) {
        const archive=el('a','Архив материалов преподавателя','btn compact');
        archive.href='/api/assessment/drafts/'+draft().id+'/files/teacher-materials.zip';p.append(archive);
      }
    }
    const orphan=data().teacher_keys.filter(k=>variants().filter(v=>v.name===k.variant).length!==1 ||
      data().teacher_keys.filter(x=>x.variant===k.variant).length!==1);
    if(orphan.length) {
      const box=el('details');box.append(el('summary','Ключи без варианта для сверки'));
      orphan.forEach(k=>{box.append(el('p',k.variant));input(box,'Название варианта ключа',k.variant,x=>k.variant=x,{locked:l});
        k.answers.forEach(a=>{input(box,'ID заявки',a.case_id,x=>a.case_id=x,{locked:l});
          input(box,'Решение',a.decision,x=>a.decision=x,{long:true,locked:l});
          input(box,'Обоснование',a.reason,x=>a.reason=x,{long:true,locked:l});});
        if(!l)box.append(btn('Удалить этот ключ',()=>{
          if(!confirm('Удалить ключ без однозначной связи?'))return;
          data().teacher_keys.splice(data().teacher_keys.indexOf(k),1);mark();render();
        }));
      });
      p.append(box);
    }
  }
  function studentPane(p) {
    if(teacherName(variants()[variant]?.name))variant=variants().findIndex(x=>!teacherName(x.name));
    const d=data(), v=variants()[variant], saved=draft();
    if(!v){p.append(el('p','Выберите вариант в разделе «Варианты».'));return;}
    const select=el('select');select.setAttribute('aria-label','Вариант комплекта');
    variants().forEach((x,i)=>{if(!teacherName(x.name)){const o=el('option',x.name);o.value=i;select.append(o);}});
    select.value=String(variant);select.onchange=()=>navigate('student',Number(select.value));p.append(select);
    p.append(el('h3','Предпросмотр инструкции'),el('h4',d.title),el('p',d.goal),el('p',d.context));
    const steps=el('ol');d.steps.forEach(x=>steps.append(el('li',x)));p.append(steps,el('p',d.tool_guidance),el('p',d.submission),el('p',d.control_question));
    p.append(el('h4','Шаблон сдачи'),el('p',d.submission_fields.join(' · ')));
    p.append(el('h4','Критерии'),el('p',d.rubric.map(r=>r.criterion+' · '+r.max_points+' балл. · '+r.description).join('\n')));
    p.append(el('h4',v.name),el('p',v.rules.join('\n')));
    allCases(v).forEach(c=>p.append(el('p','Заявка № '+c.id+' · '+c.request+' · '+c.found_item)));
    if(v.ai_responses.length)p.append(el('h4','Резервные ответы ИИ'),...v.ai_responses
      .filter(a=>linked(v.ai_responses,a.case_id,v.cases)).map(a=>el('p','Заявка № '+a.case_id+' · '+a.text)));
    p.append(el('h3','Файлы студента'));
    p.append(el('p',readiness(variant)));
    if(saved._dirty){p.append(el('p','Сохраните изменения, чтобы обновить файлы.','assessment-warning'));return;}
    const error=saved.variant_errors?.[variant];
    if(error){p.append(el('p','Комплект варианта пока не готов · '+error,'assessment-warning'));return;}
    const prefix='topic-'+String(saved.scope).replaceAll('_','-')+'-'+saved.block+'-variant-'+(variant+1);
    const files=el('div',undefined,'file-links');
    for(const [suffix,label] of [['-task.docx','Задание'],['-submission.docx','Шаблон сдачи'],['-rubric.docx','Критерии']]) {
      const file=prefix+suffix;
      if(!(saved.variant_files||[]).includes(file))continue;
      const a=el('a',label,'btn compact');a.href='/api/assessment/drafts/'+saved.id+'/files/'+file;files.append(a);
    }
    for(const [suffix,label] of [['.csv','Заявки CSV'],['.xlsx','Заявки XLSX'],['-sources.docx','Исходные материалы'],['.zip','Студенческий ZIP']]){
      const file=prefix+suffix;if(!(saved.variant_files||[]).includes(file))continue;
      const a=el('a',label,'btn compact');a.href='/api/assessment/drafts/'+saved.id+'/files/'+file;files.append(a);
    }
    p.append(files);
  }
  function render() {
    root.replaceChildren();
    if(!draft()?.content)return;
    if(variant>=variants().length)variant=Math.max(0,variants().length-1);
    if(teacherName(variants()[variant]?.name))variant=Math.max(0,variants().findIndex(x=>!teacherName(x.name)));
    const summary=el('div',undefined,'practice-summary');root.append(summary);updateSummary();
    const nav=el('div',undefined,'practice-tabs');nav.setAttribute('role','tablist');
    tabs.forEach(([id,label])=>{const b=btn(label,()=>navigate(id,variant,selected),'practice-tab');
      b.setAttribute('role','tab');b.setAttribute('aria-selected',String(id===tab));nav.append(b);});
    root.append(nav);
    const pane=el('div',undefined,'practice-pane');pane.setAttribute('role','tabpanel');
    ({task:taskPane,variants:variantsPane,grading:gradingPane,student:studentPane}[tab])(pane);
    root.append(pane);
  }
  return {render,reset,updateSummary,selectedVariant,selectVariant,describe,invalidate};
};
