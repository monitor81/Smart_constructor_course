const params=new URLSearchParams(location.search);
const id=params.get('id')||'';
const editing=location.pathname==='/edit';
let channel=crypto.randomUUID().replaceAll('-','');
const frame=document.querySelector('#deck-frame');
const $=s=>document.querySelector(s);
let revision='',slides=[],current=Math.max(1,Number(params.get('slide'))||1);
let operations=[],redo=[],selected=null,renderVersion=0,mode='add',dragged=null,saving=false,ready=false,phase=0,phaseCount=1,thumbs=new Map(),lastSaveError='';
const uuid=()=>crypto.randomUUID().replaceAll('-','');
const post=(type,extra={})=>frame.contentWindow?.postMessage({channel,type,...extra},'*');
const endpoint=action=>'/api/decks/'+id+'/'+action;
function state(){
  if(!editing)return;
  $('#save-state').textContent=saving?'Сохранение…':operations.length?'Есть несохранённые изменения':'Сохранено';
  $('#undo').disabled=!operations.length;
  $('#save').disabled=saving;
}
async function thumbnailAsset(ref,base){
  try{
    const url=new URL(ref,base);
    if(url.origin!==location.origin||!url.href.startsWith(base))return '';
    const response=await fetch(url,{cache:'no-store',redirect:'error'});
    if(!response.ok)return '';
    const blob=await response.blob();
    if(!blob.type.startsWith('image/'))return '';
    const image=new Image();
    image.src=URL.createObjectURL(blob);
    try{
      await image.decode();
      const scale=Math.min(1,480/image.width,270/image.height);
      const canvas=document.createElement('canvas');
      canvas.width=Math.max(1,Math.round(image.width*scale));
      canvas.height=Math.max(1,Math.round(image.height*scale));
      canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
      return canvas.toDataURL();
    }finally{URL.revokeObjectURL(image.src);}
  }catch{return '';}
}
async function updateThumbnails(message){
  const base=location.origin+'/media/'+id+'/';
  const draft=location.origin+'/edit-media/'+window.codexDraft?.id+'/';
  if(message.base!==base&&message.base!==draft)return;
  const assets=await Promise.all(message.refs.map(ref=>thumbnailAsset(ref,message.base)));
  if(message.channel!==channel)return;
  const previews=new Map();
  for(const item of message.thumbs){
    const body=item.body.replace(/(src|href)="studio-asset:(\d+)"/g,(_,attr,i)=>attr+'="'+(assets[i]||'')+'"');
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720">'+
      '<foreignObject width="1280" height="720"><div xmlns="http://www.w3.org/1999/xhtml" id="deck">'+
      message.style+body+'</div></foreignObject></svg>';
    previews.set(item.id,{title:item.title,src:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)});
  }
  thumbs=previews;
  navigation();
}
let renderedSlides,renderedThumbs;
function navigation(){
  current=Math.max(1,Math.min(current,slides.length||1));
  $('#slide-select').innerHTML=slides.map((s,i)=>'<option value="'+(i+1)+'">'+(i+1)+' / '+slides.length+'</option>').join('');
  $('#slide-select').value=String(current);
  $('#prev').disabled=current<=1&&(editing||phase===0);
  $('#next').disabled=current>=slides.length&&(editing||phase>=phaseCount-1);
  if($('#edit-link').href)$('#edit-link').href='/edit?id='+id+'&slide='+current;
  if(editing)$('#back-link').href='/view?id='+id+'&slide='+current;
  if(editing){
    $('#delete-slide').disabled=slides.length<=1;
    if(renderedSlides!==slides||renderedThumbs!==thumbs){
      renderedSlides=slides;renderedThumbs=thumbs;
      $('#thumbs').innerHTML=slides.map((s,i)=>{
        const preview=thumbs.get(s.id),title=esc(preview?.title||s.title);
        return '<button class="thumb" draggable="true" data-index="'+i+'" data-slide-id="'+esc(s.id)+'" title="'+title+'">'+
          '<span class="thumb-num">'+(i+1)+'</span><span class="thumb-card">'+
          (preview?'<img draggable="false" alt="" src="'+esc(preview.src)+'">':title)+'</span></button>';
      }).join('');
    }
    $('#thumbs .active')?.classList.remove('active');
    $('#thumbs').children[current-1]?.classList.add('active');
    $('#thumbs .active')?.scrollIntoView({block:'nearest'});
  }
}
function properties(obj){
  selected=obj;
  if(!editing)return;
  $('#prop-empty').hidden=!!obj;$('#prop-fields').hidden=!obj;
  if(!obj)return;
  $('#prop-x').value=obj.x;$('#prop-y').value=obj.y;
  $('#prop-width').value=obj.width;$('#prop-height').value=obj.height;
  $('#prop-font').value=Math.round(obj.fontSize||24);
  const rgb=(obj.color||'').match(/[\d.]+/g);
  if(rgb?.length>=3)$('#prop-color').value='#'+rgb.slice(0,3).map(n=>Math.round(Number(n)).toString(16).padStart(2,'0')).join('');
  $('#prop-weight').value=Number(obj.weight)>=700?'700':Number(obj.weight)>=500?'600':'400';
  $('#prop-align').value=['left','center','right'].includes(obj.align)?obj.align:'left';
  $('#prop-opacity').value=obj.opacity;$('#prop-rotate').value=obj.rotate;
  $('#text-fields').hidden=!['h1','h2','h3','h4','h5','p','li','figcaption','text'].includes(obj.tag);
  $('#svg-text-field').hidden=obj.tag!=='text';
  if(obj.tag==='text')$('#svg-text').value=obj.text||'';
  $('#replace-image').hidden=!obj.replaceable;
}
function record(op){
  operations.push(op);redo=[];state();
}
async function render(keep=current){
  const version=++renderVersion;
  const nextChannel=uuid();
  try{
    const data=await api(endpoint('render'),{revision,operations,channel:nextChannel});
    if(version!==renderVersion)return;
    slides=data.slides;thumbs=new Map();current=Math.min(keep,slides.length)||1;properties(null);navigation();
    channel=nextChannel;ready=false;frame.srcdoc=data.html;return true;
  }catch(e){toast(e.message);return false;}
}
function go(n){
  current=Math.max(1,Math.min(n,slides.length));
  properties(null);navigation();post('go',{slide:current});
}
async function structural(op,keep=current){
  record(op);await render(keep);
}
async function save(){
  if(!editing||saving)return false;
  lastSaveError='';
  saving=true;state();
  post('finish');await new Promise(r=>setTimeout(r,80));
  if(!operations.length){saving=false;state();return true;}
  try{
    const data=await api(endpoint('save'),{revision,operations});
    revision=data.revision;slides=data.slides;operations=[];redo=[];
    toast('Изменения сохранены');await render(current);return true;
  }catch(e){lastSaveError=e.message;toast(e.message);return false;}
  finally{saving=false;state();}
}
async function undo(){
  if(!operations.length)return;
  redo.push(operations.pop());state();await render(current);
}
async function repeat(){
  if(!redo.length)return;
  operations.push(redo.pop());state();await render(current);
}
function style(styles){if(selected)post('style',{styles});}
$('#svg-text').onchange=e=>{if(selected?.tag==='text')post('svg_text',{text:e.target.value});};
async function upload(file,action='add'){
  if(!file)return;
  try{
    const data=await api(endpoint('image'),file,true);
    if(action==='replace'&&selected?.replaceable)post('replace',{path:data.path});
    else await structural({type:'add_image',slide:slides[current-1].id,newId:'new-'+uuid(),path:data.path});
  }catch(e){toast(e.message);}
}
function chooseFile(action){mode=action;const f=$('#file-input');f.multiple=action==='add';f.value='';f.click();}
window.addEventListener('message',async e=>{
  const m=e.data;if(e.source!==frame.contentWindow||!m||m.channel!==channel)return;
  if(m.type==='ready'){ready=true;post('go',{slide:current});}
  if(m.type==='thumbnails'&&editing&&Array.isArray(m.thumbs)){await updateThumbnails(m);}
  if(m.type==='position'&&ready){current=m.current;phase=m.step||0;phaseCount=m.count||1;navigation();}
  if(m.type==='selected')properties(m.object);
  if(m.type==='operation'&&editing){
    record(m.op);
    if(m.op.type==='duplicate')await render(current);
  }
  if(m.type==='file'&&editing)await upload(m.file);
  if(m.type==='shortcut'&&editing){
    if(m.key==='s')await save();
    else if(m.key==='y'||m.shift)await repeat();
    else await undo();
  }
});
$('#prev').onclick=()=>editing?go(current-1):post('step',{direction:-1});
$('#next').onclick=()=>editing?go(current+1):post('step',{direction:1});
$('#slide-select').onchange=e=>go(Number(e.target.value));
$('#full-btn').onclick=()=>document.fullscreenElement?document.exitFullscreen():$('#canvas-area').requestFullscreen();
$('#toggle-thumbs').onclick=()=>$('#thumb-panel').hidden=!$('#thumb-panel').hidden;
$('#toggle-props').onclick=()=>$('#properties').hidden=!$('#properties').hidden;
$('#add-text').onclick=()=>structural({type:'add_text',slide:slides[current-1].id,newId:'new-'+uuid()});
$('#add-image').onclick=()=>chooseFile('add');
$('#replace-image').onclick=()=>chooseFile('replace');
$('#file-input').onchange=async e=>{for(const f of e.target.files)await upload(f,mode);};
document.addEventListener('paste',async e=>{
  if(!editing||!e.clipboardData?.files.length)return;
  e.preventDefault();for(const f of e.clipboardData.files)await upload(f);
});
$('#add-slide').onclick=()=>structural({type:'add_slide',newId:'new-'+uuid()},slides.length+1);
$('#duplicate-slide').onclick=()=>structural({type:'duplicate_slide',slide:slides[current-1].id,nonce:uuid()},current+1);
$('#delete-slide').onclick=()=>structural({type:'delete_slide',slide:slides[current-1].id},Math.max(1,current-1));
$('#thumbs').onclick=e=>{const b=e.target.closest('[data-index]');if(b)go(Number(b.dataset.index)+1);};
$('#thumbs').ondragstart=e=>{const b=e.target.closest('[data-index]');if(b){dragged=Number(b.dataset.index);e.dataTransfer.effectAllowed='move';}};
$('#thumbs').ondragover=e=>{e.preventDefault();};
$('#thumbs').ondrop=async e=>{
  e.preventDefault();const b=e.target.closest('[data-index]');
  if(b&&dragged!==null){const index=Number(b.dataset.index);await structural({type:'move_slide',slide:slides[dragged].id,index},index+1);}
  dragged=null;
};
$('#thumbs').ondragend=()=>dragged=null;
for(const [field,css,convert] of [
  ['font','font-size',v=>v+'px'],['color','color',v=>v],['weight','font-weight',v=>v],
  ['align','text-align',v=>v],['width','width',v=>Math.max(16,Number(v))+'px'],
  ['height','height',v=>Math.max(16,Number(v))+'px'],['opacity','opacity',v=>v],
  ['rotate','rotate',v=>Number(v)+'deg'],['layer','z-index',v=>v]
]){
  $('#prop-'+field).onchange=e=>style({[css]:convert(e.target.value)});
}
$('#prop-x').onchange=e=>{if(selected)style({translate:(selected.tx+Number(e.target.value)-selected.x)+'px '+selected.ty+'px'});};
$('#prop-y').onchange=e=>{if(selected)style({translate:selected.tx+'px '+(selected.ty+Number(e.target.value)-selected.y)+'px'});};
$('#center-object').onclick=()=>{if(selected)style({translate:(selected.tx+640-selected.width/2-selected.x)+'px '+(selected.ty+360-selected.height/2-selected.y)+'px'});};
$('#duplicate-object').onclick=()=>post('duplicate',{nonce:uuid()});
$('#delete-object').onclick=()=>post('delete');
$('#undo').onclick=undo;$('#save').onclick=save;
const leave=$('#leave-dialog');let destination='/';
document.addEventListener('click',e=>{
  const a=e.target.closest('a[href]');
  if(editing&&operations.length&&a&&a.origin===location.origin){
    e.preventDefault();destination=a.href;leave.showModal();
  }
});
leave.addEventListener('close',async()=>{
  if(leave.returnValue==='discard'){operations=[];location.href=destination;}
  if(leave.returnValue==='save'){await save();if(!operations.length)location.href=destination;}
});
window.addEventListener('beforeunload',e=>{if(operations.length){e.preventDefault();e.returnValue='';}});
document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&editing&&['s','z','y'].includes(e.key.toLowerCase())){
    e.preventDefault();const k=e.key.toLowerCase();if(k==='s')save();else if(k==='y'||e.shiftKey)repeat();else undo();
  }
  if(!editing&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();post('step',{direction:e.key==='ArrowRight'?1:-1});}
});
async function init(){
  try{
    const [course,data]=await Promise.all([api('/api/course'),api('/api/decks/'+id)]);
    const lecture=course.lectures.find(x=>x.id===id);
    if(!lecture||!lecture.exists)throw new Error('Презентация не найдена');
    $('#deck-title').textContent=lecture.number+' · '+lecture.title;
  document.title=lecture.title+' · ПараВайб';
    $('#mode-label').textContent=editing?'Редактирование':'Просмотр';
    revision=data.revision;slides=data.slides;navigation();
    $('#view-actions').hidden=editing;$('#edit-actions').hidden=!editing;
    $('#editor-tools').hidden=!editing;$('#thumb-panel').hidden=!editing;$('#properties').hidden=!editing;
    $('#edit-link').href='/edit?id='+id+'&slide='+current;
    $('#download-link').href='/download/'+id;
    if(editing)$('#back-link').href='/view?id='+id+'&slide='+current;
    if(editing)await render(current);
    else frame.src='/deck/'+id+'?channel='+channel;
    state();
    window.dispatchEvent(new Event('studio-editor-ready'));
  }catch(e){toast(e.message);$('#deck-title').textContent=e.message;}
}
init();
