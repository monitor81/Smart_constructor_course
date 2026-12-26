const theoryId=new URLSearchParams(location.search).get('id')||'';
let theoryJob=new URLSearchParams(location.search).get('job'), lecture=null, savedDoc=null;
let draftView=null, dirty=false, savingTheory=false, selection=null, selectedFigure=null, pollTimer=null;
let saveError='', imageTarget=null, draggedFigure=null, uploadSequence=0;
const uploads=new Map();
const assetPattern=/^assets\/[a-f0-9]{32}\.(?:png|jpg|webp|gif|svg)$/;
const tq=s=>document.querySelector(s), content=tq('#theory-content');
const theoryEndpoint=action=>'/api/theory/'+theoryId+(action?'/'+action:'');
function displayHtml(html){
  const holder=document.createElement('template');holder.innerHTML=html||'';
  holder.content.querySelectorAll('img[src^="assets/"]').forEach(img=>img.src='/theory-media/'+theoryId+'/'+img.getAttribute('src'));
  content.replaceChildren(holder.content);TheoryLayout.apply(content);
  selectedFigure=null;selection=null;tq('#image-tools').hidden=true;
}
function setState(){
  tq('#theory-save-state').textContent=savingTheory?(activeUploads().some(u=>u.state==='loading')?'Загрузка изображений…':'Сохранение…'):saveError|| (dirty?'Есть несохранённые изменения':savedDoc?'Сохранено':'');
  tq('#theory-save').disabled=!savedDoc||!!draftView||savingTheory;
  tq('#theory-pdf').disabled=!savedDoc||!!draftView||savingTheory;
  content.contentEditable=String(!!savedDoc&&!draftView&&!savingTheory);
  tq('#format-tools').hidden=!savedDoc||!!draftView;
  tq('#format-tools').inert=savingTheory;tq('#image-tools').inert=savingTheory;
  tq('#theory-regenerate').disabled=!savedDoc||!!draftView;
}
function markDirty(){if(!draftView&&savedDoc){dirty=true;saveError='';setState();}}
function assetReference(raw){
  if(assetPattern.test(raw||''))return raw;
  try{
    const url=new URL(raw,location.href), prefix='/theory-media/'+theoryId+'/';
    const ref=url.pathname.startsWith(prefix)?url.pathname.slice(prefix.length):'';
    return url.origin===location.origin&&!url.search&&!url.hash&&assetPattern.test(ref)?ref:null;
  }catch{return null;}
}
function currentHtml(){
  const holder=document.createElement('template');holder.innerHTML=content.innerHTML;
  const clone=holder.content;
  clone.querySelectorAll('.selected').forEach(el=>el.classList.remove('selected'));
  clone.querySelectorAll('.image-row').forEach(row=>row.removeAttribute('style'));
  clone.querySelectorAll('img').forEach(img=>{
    const ref=assetReference(img.getAttribute('src'));
    if(ref)img.setAttribute('src',ref);
    const width=img.style.width;
    if(/^(?:[1-9]\d?|100)%$/.test(width))img.setAttribute('style','width:'+width);
  });
  return holder.innerHTML;
}
function notice(message,actions=[]){
  const box=tq('#theory-notice');box.replaceChildren();box.hidden=!message;
  if(!message)return;
  const text=document.createElement('span');text.textContent=message;box.append(text);
  for(const [label,action] of actions){
    const b=document.createElement('button');b.className='btn compact';b.textContent=label;b.onclick=action;box.append(b);
  }
}
function confirmTheory(title,message,yes){
  const dialog=tq('#theory-confirm');
  tq('#theory-confirm-title').textContent=title;tq('#theory-confirm-text').textContent=message;
  tq('#theory-confirm-yes').textContent=yes;
  return new Promise(resolve=>{
    tq('#theory-confirm-yes').onclick=()=>{dialog.close();resolve(true);};
    tq('#theory-confirm-no').onclick=()=>{dialog.close();resolve(false);};
    dialog.oncancel=()=>resolve(false);dialog.showModal();
  });
}
async function saveTheory(){
  if(savingTheory||!savedDoc||draftView)return false;
  if(!dirty)return true;
  savingTheory=true;saveError='';setState();
  try{
    await Promise.all(activeUploads().map(upload=>upload.promise));
    const failed=activeUploads().find(upload=>upload.state==='failed');
    if(failed)throw new Error('Не удалось загрузить «'+failed.name+'». Выберите изображение и загрузите его повторно.');
    const html=currentHtml();
    const result=await api(theoryEndpoint('save'),{html,revision:savedDoc.revision});
    savedDoc=result.document;dirty=false;displayHtml(savedDoc.html);notice('');toast('Материал сохранён');return true;
  }catch(e){saveError='Не сохранено · '+e.message;toast(e.message);notice(e.message);return false;}
  finally{savingTheory=false;setState();}
}
tq('#theory-save').onclick=saveTheory;
tq('#theory-pdf').onclick=async()=>{
  if(dirty){
    if(!await confirmTheory('Есть несохранённые правки','Для PDF нужна сохранённая редакция.','Сохранить и экспортировать'))return;
    if(!await saveTheory())return;
  }
  const button=tq('#theory-pdf');button.disabled=true;button.textContent='Экспорт…';
  try{
    const response=await fetch(theoryEndpoint('pdf'));
    if(!response.ok){const data=await response.json();throw new Error(data.error||'Ошибка экспорта');}
    const encoded=response.headers.get('X-Theory-Formula-Warnings');
    let warnings=[];
    if(encoded){
      const binary=atob(encoded.replace(/-/g,'+').replace(/_/g,'/'));
      warnings=JSON.parse(new TextDecoder().decode(Uint8Array.from(binary,c=>c.charCodeAt(0))));
    }
    const url=URL.createObjectURL(await response.blob()), a=document.createElement('a');
    a.href=url;a.download='lecture-'+theoryId+'.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
    if(warnings.length)notice('PDF создан. Некорректные формулы оставлены в исходном виде. Проверьте '+
      warnings.map(w=>'№'+w.number+' '+w.source).join(' · '));
    else notice('');
  }catch(e){toast(e.message);notice(e.message);}
  finally{button.innerHTML='<span data-icon="download"></span> Экспорт PDF';fillIcons();setState();}
};
async function prepareGenerator(metadata){
  if(dirty){
    if(!await confirmTheory('Есть несохранённые правки','Сохраните текущий документ перед созданием нового черновика.','Сохранить и продолжить'))return;
    if(!await saveTheory())return;
  }
  openTheoryGenerator(lecture,metadata||{});
}
tq('#theory-regenerate').onclick=async()=>{
  tq('#theory-regenerate').closest('details').open=false;
  await prepareGenerator({connection:savedDoc?.metadata?.connection});
};
async function showTheoryDraft(key){
  if(dirty){
    if(!await confirmTheory('Есть несохранённые правки','Сохраните документ перед просмотром черновика.','Сохранить и открыть'))return;
    if(!await saveTheory())return;
  }
  try{
    const result=await api(theoryEndpoint('draft/'+key));
    draftView=result.draft;displayHtml(draftView.html);tq('#theory-draft-bar').hidden=false;
    tq('#theory-show-draft').closest('details').open=false;notice('');setState();
  }catch(e){toast(e.message);}
}
function backToDocument(){
  draftView=null;tq('#theory-draft-bar').hidden=true;displayHtml(savedDoc?.html);setState();
}
tq('#theory-draft-back').onclick=backToDocument;
tq('#theory-draft-apply').onclick=async()=>{
  if(!draftView)return;
  try{
    const result=await api(theoryEndpoint('apply'),{id:draftView.id});
    savedDoc=result.document;dirty=false;backToDocument();notice('Черновик применён');toast('Материал сохранён');await refreshTheory(false);
  }catch(e){toast(e.message);notice(e.message);}
};
tq('#theory-draft-cancel').onclick=async()=>{
  if(!draftView)return;
  try{await api(theoryEndpoint('cancel'),{id:draftView.id});backToDocument();await refreshTheory(false);toast('Черновик отменён');}
  catch(e){toast(e.message);}
};
async function recoverTheory(key,message=''){
  try{
    const result=await api(theoryEndpoint('raw/'+key)), dialog=tq('#theory-recovery');
    tq('#theory-recovery-text').value=result.raw;tq('#theory-recovery-error').textContent=message;
    tq('#theory-recovery-close').onclick=()=>dialog.close();
    tq('#theory-recovery-form').onsubmit=async e=>{
      e.preventDefault();const button=tq('#theory-recovery-submit');button.disabled=true;
      try{
        await api(theoryEndpoint('recover'),{id:key,raw:tq('#theory-recovery-text').value});
        dialog.close();theoryJob=key;await refreshTheory(true);
      }catch(err){tq('#theory-recovery-error').textContent=err.message;}
      finally{button.disabled=false;}
    };
    dialog.showModal();
  }catch(e){toast(e.message);notice(e.message);}
}
async function refreshTheory(initial){
  try{
    const data=await api(theoryEndpoint());
    lecture=data.lecture;tq('#theory-title').textContent=lecture.number+' · '+lecture.title;
    document.title=lecture.title+' · ПараВайб';
    const prior=savedDoc;
    if(!dirty&&!draftView){
      savedDoc=data.document;
      if(initial||prior?.revision!==savedDoc?.revision)displayHtml(savedDoc?.html);
    }
    const running=data.drafts.find(d=>d.state==='running');
    const ready=data.drafts.find(d=>d.state==='ready');
    const failed=['error','incomplete'].includes(data.drafts[0]?.state)?data.drafts[0]:null;
    const show=tq('#theory-show-draft');show.hidden=!ready;show.onclick=()=>showTheoryDraft(ready.id);
    const list=tq('#theory-draft-list');list.replaceChildren();
    const others=data.drafts.filter(d=>d.state==='ready').slice(1);
    for(const draft of others){
      const b=document.createElement('button');b.textContent='Черновик '+new Date(draft.created).toLocaleString('ru-RU');
      b.onclick=()=>showTheoryDraft(draft.id);list.append(b);
    }
    for(const draft of data.drafts.filter(d=>d.state==='incomplete')){
      const b=document.createElement('button');
      b.textContent='Неполный черновик '+new Date(draft.created).toLocaleString('ru-RU');
      b.onclick=()=>recoverTheory(draft.id,draft.message);list.append(b);
    }
    if(!draftView){
      if(running)notice('Создаётся материал…');
      else if(failed&&(!ready||failed.created>ready.created)){
        const actions=[['Повторить',()=>prepareGenerator(failed.metadata)]];
        if(failed.recover)actions.unshift(['Восстановить текст',()=>recoverTheory(failed.id,failed.message)]);
        notice(failed.message,actions);
      }else if(ready)notice('Новый черновик готов к просмотру.',[['Открыть черновик',()=>showTheoryDraft(ready.id)]]);
      else if(initial||running===undefined)notice('');
    }
    if(theoryJob&&!running&&!dirty){
      const requested=data.drafts.find(d=>d.id===theoryJob);
      theoryJob=null;history.replaceState(null,'','/theory?id='+theoryId);
      if(requested?.state==='ready'&&!draftView)await showTheoryDraft(requested.id);
    }
    setState();clearTimeout(pollTimer);
    if(running)pollTimer=setTimeout(()=>refreshTheory(false),2000);
  }catch(e){notice(e.message);toast(e.message);}
}
document.addEventListener('selectionchange',()=>{
  const s=window.getSelection();
  if(s.rangeCount&&content.contains(s.anchorNode))selection=s.getRangeAt(0).cloneRange();
});
function restoreSelection(){
  content.focus({preventScroll:true});const s=window.getSelection();
  if(selection&&content.contains(selection.commonAncestorContainer)){s.removeAllRanges();s.addRange(selection);}
}
function command(name,value=null){
  if(draftView||!savedDoc||savingTheory)return;
  const x=window.scrollX,y=window.scrollY,positions=[];
  for(let el=content.parentElement;el;el=el.parentElement){
    if(el.scrollHeight>el.clientHeight&&el!==document.scrollingElement)positions.push([el,el.scrollLeft,el.scrollTop]);
  }
  restoreSelection();document.execCommand(name,false,value);markDirty();
  const restore=()=>{
    for(const [el,left,top] of positions){el.scrollLeft=left;el.scrollTop=top;}
    window.scrollTo(x,y);
  };
  restore();requestAnimationFrame(restore);
}
const toolbar=tq('.theory-toolbar');
new ResizeObserver(()=>document.documentElement.style.setProperty('--theory-toolbar-height',toolbar.offsetHeight+'px')).observe(toolbar);
tq('#format-tools').addEventListener('mousedown',e=>{if(e.target.closest('button'))e.preventDefault();});
tq('#format-tools').onclick=e=>{const b=e.target.closest('[data-command]');if(b)command(b.dataset.command);};
tq('#format-block').onchange=e=>command('formatBlock',e.target.value);
tq('#format-link').onclick=()=>{
  const url=prompt('Адрес ссылки (https://…)');if(!url)return;
  try{const parsed=new URL(url);if(!['https:','http:','mailto:'].includes(parsed.protocol))throw new Error();
    command('createLink',url);}catch{toast('Укажите ссылку HTTP, HTTPS или mailto');}
};
tq('#format-table').onclick=()=>command('insertHTML','<table><thead><tr><th>Столбец 1</th><th>Столбец 2</th></tr></thead><tbody><tr><td>Значение</td><td>Значение</td></tr></tbody></table><p><br></p>');
function activeUploads(){
  const active=[];
  for(const [id,upload] of uploads){
    if(content.contains(upload.figure)&&upload.figure.dataset.uploadId===id)active.push(upload);
    else uploads.delete(id);
  }
  return active;
}
function chooseImages(target=null){
  imageTarget=target;
  const input=tq('#theory-image-file');input.multiple=!target;input.value='';input.click();
}
function uploadPlaceholder(file,id){
  const figure=document.createElement('figure');
  figure.className='image-upload';figure.contentEditable='false';figure.dataset.uploadId=id;
  const label=document.createElement('span');label.textContent='Загрузка: '+file.name;figure.append(label);
  return figure;
}
function beginUpload(file,figure,id){
  figure.dataset.uploadId=id;
  const upload={figure,name:file.name,state:'loading',promise:null};uploads.set(id,upload);
  upload.promise=(async()=>{
    try{
      const result=await api(theoryEndpoint('image'),file,true);
      if(!assetPattern.test(result.path||''))throw new Error('Сервер вернул неверный путь');
      if(!content.contains(figure)||figure.dataset.uploadId!==id)return;
      let img=figure.querySelector('img');
      if(!img){
        figure.replaceChildren();figure.className='align-center';figure.removeAttribute('contenteditable');
        img=document.createElement('img');img.style.width='60%';img.alt='';
        figure.append(img,document.createElement('figcaption'));
      }
      img.setAttribute('src','/theory-media/'+theoryId+'/'+result.path);
      delete figure.dataset.uploadId;figure.classList.remove('upload-failed');uploads.delete(id);
      if(selectedFigure===figure)selectFigure(figure);
    }catch(error){
      if(!content.contains(figure)||figure.dataset.uploadId!==id)return;
      upload.state='failed';figure.classList.add('upload-failed');
      if(!figure.querySelector('img')){
        figure.textContent='Не удалось загрузить «'+file.name+'». Выберите рисунок и нажмите «Заменить».';
      }
      if(selectedFigure===figure)selectFigure(figure);
      notice('Не удалось загрузить «'+file.name+'»: '+error.message);
    }
  })();
}
tq('#format-image').onclick=()=>chooseImages();
tq('#image-replace').onclick=()=>{if(selectedFigure)chooseImages(selectedFigure);};
tq('#theory-image-file').onchange=e=>{
  const files=Array.from(e.target.files), target=imageTarget;
  e.target.value='';e.target.multiple=true;imageTarget=null;
  if(!files.length)return;
  if(target){
    if(!content.contains(target))return;
    const id=String(++uploadSequence);
    beginUpload(files[0],target,id);markDirty();return;
  }
  const items=files.map(file=>{
    const id=String(++uploadSequence);
    return {file,id,figure:uploadPlaceholder(file,id)};
  });
  command('insertHTML',items.map(item=>item.figure.outerHTML).join('')+'<p><br></p>');
  for(const item of items){
    const figure=content.querySelector('[data-upload-id="'+item.id+'"]');
    if(figure)beginUpload(item.file,figure,item.id);
  }
  const last=content.querySelector('[data-upload-id="'+items[items.length-1].id+'"]');
  if(last)selectFigure(last);
};
function selectFigure(figure){
  if(selectedFigure)selectedFigure.classList.remove('selected');
  selectedFigure=figure;tq('#image-tools').hidden=!figure;
  if(!figure){tq('#row-tools').hidden=true;return;}
  figure.classList.add('selected');
  const img=figure.querySelector('img');
  document.querySelectorAll('[data-image-option]').forEach(el=>el.hidden=!img);
  tq('#image-cancel-upload').hidden=!(img&&figure.dataset.uploadId);
  tq('#image-replace').textContent=img?'Заменить':'Выбрать файл';
  tq('#image-row').textContent=figure.parentElement?.classList.contains('image-row')?'Отдельно':'В ряд';
  updateRowTools();
  if(!img)return;
  const sized=!!TheoryLayout.settings(figure.parentElement);
  document.querySelectorAll('[data-single-size]').forEach(el=>el.hidden=sized);
  tq('#image-width').value=parseInt(img.style.width)||60;
  tq('#image-align').value=['left','center','right'].find(x=>figure.classList.contains('align-'+x))||'left';
  tq('#image-caption').value=figure.querySelector('figcaption')?.textContent||'';
  tq('#image-alt').value=img.alt||'';
}
content.addEventListener('click',e=>{
  const figure=e.target.closest('figure');
  if(!draftView)selectFigure(figure&&(figure.querySelector('img')||figure.dataset.uploadId)?figure:null);
});
content.addEventListener('input',markDirty);
content.addEventListener('paste',e=>{
  e.preventDefault();command('insertText',e.clipboardData.getData('text/plain'));
});
tq('#image-width').oninput=e=>{if(selectedFigure){selectedFigure.querySelector('img').style.width=e.target.value+'%';markDirty();}};
tq('#image-align').onchange=e=>{if(selectedFigure){
  selectedFigure.classList.remove('align-left','align-center','align-right');
  selectedFigure.classList.add('align-'+e.target.value);markDirty();
}};
tq('#image-alt').oninput=e=>{if(selectedFigure){selectedFigure.querySelector('img').alt=e.target.value;markDirty();}};
tq('#image-caption').oninput=e=>{
  if(!selectedFigure)return;
  let caption=selectedFigure.querySelector('figcaption');
  if(!caption){caption=document.createElement('figcaption');selectedFigure.append(caption);}
  caption.textContent=e.target.value;markDirty();
};
tq('#image-cancel-upload').onclick=()=>{
  if(!selectedFigure?.querySelector('img'))return;
  delete selectedFigure.dataset.uploadId;selectedFigure.classList.remove('upload-failed');
  activeUploads();selectFigure(selectedFigure);markDirty();notice('');
};
function selectedRow(){
  const row=selectedFigure?.parentElement;
  return row?.classList.contains('image-row')?row:null;
}
function updateRowTools(){
  const row=selectedRow(), value=row&&TheoryLayout.settings(row);
  tq('#row-tools').hidden=!row;
  document.querySelectorAll('[data-row-size]').forEach(el=>el.hidden=!value);
  if(!value)return;
  tq('#row-width').max=String(Math.max(80,Math.min(1200,TheoryLayout.maxWidth(row))));
  tq('#row-width').value=value.width;tq('#row-height').value=value.height;tq('#row-fit').value=value.fit;
}
function setRowSize(row,width,height,fit){
  if(!row||!Number.isFinite(width)||!Number.isFinite(height))return;
  width=Math.round(width);height=Math.round(height);
  const max=Math.max(80,Math.min(1200,TheoryLayout.maxWidth(row)));
  if(width>max){height=Math.round(height*max/width);width=max;}
  width=Math.max(80,width);height=Math.max(60,Math.min(1000,height));
  TheoryLayout.set(row,width,height,fit);markDirty();
}
tq('#row-equalize').onclick=()=>{
  const row=selectedRow();if(!row)return;
  if(!TheoryLayout.settings(row)){
    const width=Math.max(80,Math.min(1200,TheoryLayout.maxWidth(row)));
    setRowSize(row,width,Math.round(width*.75),'contain');
  }
  updateRowTools();
};
function changeRowSize(){
  const row=selectedRow(), width=Number(tq('#row-width').value),height=Number(tq('#row-height').value);
  if(!row||width<80||height<60||height>1000)return;
  setRowSize(row,width,height,tq('#row-fit').value);
}
tq('#row-width').oninput=changeRowSize;tq('#row-height').oninput=changeRowSize;
tq('#row-width').onchange=updateRowTools;tq('#row-height').onchange=updateRowTools;
tq('#row-fit').onchange=()=>{changeRowSize();updateRowTools();};
function removeEmptyRow(row){
  if(!row?.classList.contains('image-row'))return;
  const figures=TheoryLayout.figures(row);
  if(figures.length<2){
    figures.forEach(TheoryLayout.unwrap);row.replaceWith(...figures);
  }else TheoryLayout.sync(row);
}
tq('#image-remove').onclick=()=>{if(selectedFigure){
  const row=selectedFigure.parentElement;selectedFigure.remove();removeEmptyRow(row);
  selectFigure(null);activeUploads();markDirty();notice('');
}};
function groupFigures(source,target){
  if(source===target)return;
  const old=source.parentElement;
  let row=target.parentElement;
  if(row.classList.contains('image-row')){
    if(old===row)return;
    row.append(source);
  }else{
    row=document.createElement('div');row.className='image-row';
    const sourceFirst=old===target.parentElement&&!!(source.compareDocumentPosition(target)&Node.DOCUMENT_POSITION_FOLLOWING);
    (sourceFirst?source:target).before(row);
    if(sourceFirst)row.append(source,target);else row.append(target,source);
  }
  removeEmptyRow(old);TheoryLayout.sync(row);selectFigure(source);markDirty();
}
function adjacentFigure(figure){
  const search=direction=>{
    let node=figure[direction];
    while(node&&node.tagName==='P'&&!node.textContent.trim()&&!node.querySelector('img'))node=node[direction];
    if(node?.matches('figure')&&node.querySelector('img'))return node;
    if(node?.classList.contains('image-row'))return node.querySelector('figure:has(img)');
    return null;
  };
  return search('nextElementSibling')||search('previousElementSibling');
}
tq('#image-row').onclick=()=>{
  if(!selectedFigure?.querySelector('img'))return;
  const row=selectedFigure.parentElement;
  if(row.classList.contains('image-row')){
    TheoryLayout.unwrap(selectedFigure);row.after(selectedFigure);removeEmptyRow(row);selectFigure(selectedFigure);markDirty();return;
  }
  const neighbor=adjacentFigure(selectedFigure);
  if(!neighbor){notice('Разместите рядом ещё одно изображение, чтобы объединить их в ряд.');return;}
  groupFigures(selectedFigure,neighbor);notice('');
};
content.addEventListener('dragstart',e=>{
  const figure=e.target.closest('figure');
  if(draftView||savingTheory||!figure?.querySelector('img')||!e.target.matches('img,figure'))return;
  draggedFigure=figure;e.dataTransfer.setData('application/x-studio-theory-figure','1');
  e.dataTransfer.effectAllowed='move';
});
content.addEventListener('dragover',e=>{
  if(draggedFigure){e.preventDefault();e.dataTransfer.dropEffect='move';}
});
content.addEventListener('drop',e=>{
  // Avoid the browser inserting an absolute URL or an external image into the document.
  e.preventDefault();
  if(!draggedFigure||draftView||savingTheory)return;
  const source=draggedFigure, target=e.target.closest('figure');
  if(target?.querySelector('img')&&target!==source)groupFigures(source,target);
  else if(!target){
    let block=e.target;
    while(block.parentElement&&block.parentElement!==content)block=block.parentElement;
    if(block.parentElement===content&&block!==source&&block!==source.parentElement){
      const old=source.parentElement, rect=block.getBoundingClientRect();
      TheoryLayout.unwrap(source);
      if(e.clientY<rect.top+rect.height/2)block.before(source);else block.after(source);
      removeEmptyRow(old);selectFigure(source);markDirty();
    }
  }
  draggedFigure=null;
});
document.addEventListener('dragend',()=>{draggedFigure=null;});
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
setState();refreshTheory(true);
