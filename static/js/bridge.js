(() => {
  'use strict';
  const {channel,editing}=window.__studioConfig;
  const send=(type,extra={})=>parent.postMessage({channel,type,...extra},'*');
  let selected=null, editingText=null, overlay=null, current=1, total=1, step=0, navigationReady=false;
  const css=document.createElement('style');
  css.textContent='body{grid-template-rows:minmax(0,1fr)!important}.toolbar{display:none!important}';
  if(editing)css.textContent+='[data-studio-id]:not(section){cursor:move}.studio-overlay{position:fixed;z-index:2147483647;pointer-events:none;border:2px solid #6267ed;box-sizing:border-box}.studio-handle{position:absolute;width:10px;height:10px;background:white;border:2px solid #6267ed;border-radius:2px;pointer-events:auto;transform:translate(-50%,-50%)}';
  document.head.append(css);
  const slides=()=>[...document.querySelectorAll('#deck > section.slide')];
  const object=el=>el?.closest?.('[data-studio-id]:not(section)');
  function slideId(){return slides()[current-1]?.dataset.studioId;}
  function state(){
    send('position',{current,total,step,count:Number(slides()[current-1]?.dataset.stepCount)||1,slideId:slideId()});
  }
  function geometry(el){
    const r=el.getBoundingClientRect(), deck=document.querySelector('#deck');
    const scale=deck?deck.getBoundingClientRect().width/(deck.offsetWidth||1280):1;
    return {r,scale:scale||1};
  }
  function props(el){
    const c=getComputedStyle(el),{r,scale}=geometry(el);
    const tr=(el.style.translate||'0px 0px').split(/\s+/).map(parseFloat);
    const deck=document.querySelector('#deck')?.getBoundingClientRect();
    return {id:el.dataset.studioId,tag:el.tagName.toLowerCase(),replaceable:canReplace(el),
      x:Math.round((r.left-(deck?.left||0))/scale),y:Math.round((r.top-(deck?.top||0))/scale),
      tx:tr[0]||0,ty:tr[1]||0,
      width:Math.round(r.width/scale),height:Math.round(r.height/scale),
      fontSize:parseFloat(c.fontSize),color:el.tagName.toLowerCase()==='text'?c.fill:c.color,
      text:el.tagName.toLowerCase()==='text'?el.textContent:undefined,weight:c.fontWeight,align:c.textAlign,
      opacity:c.opacity,rotate:parseFloat(el.style.rotate)||0};
  }
  function canReplace(el){
    if(!el)return false;
    const tag=el.tagName.toLowerCase();
    return ['img','svg','canvas'].includes(tag)||(tag==='g'&&el.hasAttribute('data-editable')&&!!el.dataset.imageBox);
  }
  function draw(){
    if(!overlay||!selected||!selected.isConnected){if(overlay)overlay.hidden=true;return;}
    const r=selected.getBoundingClientRect();
    overlay.hidden=!r.width||!r.height;
    Object.assign(overlay.style,{left:r.left+'px',top:r.top+'px',width:r.width+'px',height:r.height+'px'});
  }
  function select(el){
    selected=el;
    if(!overlay){
      overlay=document.createElement('div');overlay.className='studio-overlay';document.body.append(overlay);
      for(const [x,y,cursor] of [[0,0,'nwse'],[50,0,'ns'],[100,0,'nesw'],[100,50,'ew'],[100,100,'nwse'],[50,100,'ns'],[0,100,'nesw'],[0,50,'ew']]){
        const h=document.createElement('i');h.className='studio-handle';
        Object.assign(h.style,{left:x+'%',top:y+'%',cursor:cursor+'-resize'});
        h.addEventListener('pointerdown',e=>drag(e,true,x,y));overlay.append(h);
      }
    }
    draw();send('selected',{object:el?props(el):null});
  }
  function changeStyle(el,styles){
    if(el.tagName.toLowerCase()==='text'&&'color' in styles){
      styles={...styles,fill:styles.color};delete styles.color;
    }
    if('z-index' in styles&&getComputedStyle(el).position==='static')styles.position='relative';
    Object.entries(styles).forEach(([k,v])=>el.style.setProperty(k,v));
    send('operation',{op:{type:'style',id:el.dataset.studioId,styles}});
    draw();send('selected',{object:props(el)});
  }
  function drag(e,resize=false,hx=50,hy=50){
    if(!selected||editingText||e.button!==0)return;
    e.preventDefault();e.stopPropagation();
    const el=selected,{r,scale}=geometry(el),p=props(el);
    const sx=e.clientX,sy=e.clientY;
    let styles=null;
    function move(ev){
      const dx=(ev.clientX-sx)/scale,dy=(ev.clientY-sy)/scale;
      if(!resize)styles={translate:(p.tx+dx).toFixed(1)+'px '+(p.ty+dy).toFixed(1)+'px'};
      else {
        let w=p.width+(hx===100?dx:hx===0?-dx:0),h=p.height+(hy===100?dy:hy===0?-dy:0);
        if(el.tagName.toLowerCase()==='img'&&!ev.altKey){
          if(hx===50)w=h*p.width/p.height;
          else h=w*p.height/p.width;
        }
        w=Math.max(16,w);h=Math.max(16,h);
        const tx=p.tx+(hx===0?p.width-w:0),ty=p.ty+(hy===0?p.height-h:0);
        styles={width:w.toFixed(1)+'px',height:h.toFixed(1)+'px',translate:tx.toFixed(1)+'px '+ty.toFixed(1)+'px'};
      }
      Object.entries(styles).forEach(([k,v])=>el.style.setProperty(k,v));draw();
    }
    function up(){
      document.removeEventListener('pointermove',move);document.removeEventListener('pointerup',up);
      if(styles)changeStyle(el,styles);
    }
    document.addEventListener('pointermove',move);document.addEventListener('pointerup',up,{once:true});
  }
  function finishText(){
    if(!editingText)return;
    const el=editingText;editingText=null;el.removeAttribute('contenteditable');
    const value=el.textContent;
    if(value!==el.__oldText)send('operation',{op:{type:'text',id:el.dataset.studioId,text:value}});
    draw();
  }
  if(editing){
    document.addEventListener('pointerdown',e=>{
      if(e.target.closest('.studio-overlay'))return;
      if(editingText?.contains(e.target))return;
      finishText();
      const el=object(e.target);
      if(!el){select(null);return;}
      e.preventDefault();e.stopPropagation();select(el);drag(e);
    },true);
    document.addEventListener('dblclick',e=>{
      const el=object(e.target);
      if(!el||!el.matches('h1,h2,h3,h4,h5,p,li,figcaption'))return;
      e.preventDefault();e.stopPropagation();select(el);editingText=el;
      el.__oldText=el.textContent;el.contentEditable='true';el.focus();
      el.addEventListener('blur',finishText,{once:true});
    },true);
    document.addEventListener('click',e=>{if(!editingText&&object(e.target)){e.preventDefault();e.stopPropagation();}},true);
    document.addEventListener('dragover',e=>{e.preventDefault();});
    document.addEventListener('drop',e=>{e.preventDefault();for(const file of e.dataTransfer.files)send('file',{file});});
    document.addEventListener('paste',e=>{
      const files=[...e.clipboardData.files];
      if(files.length){e.preventDefault();files.forEach(file=>send('file',{file}));}
    });
  }
  document.addEventListener('presentationchange',e=>{
    navigationReady=true;
    current=e.detail.slide;step=e.detail.step;total=slides().length;
    if(editing){finishText();select(null);}
    state();
  });
  document.addEventListener('keydown',e=>{
    if(editingText&&e.key!=='Escape'&&!((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'))return;
    const k=e.key.toLowerCase();
    if((e.ctrlKey||e.metaKey)&&['s','z','y'].includes(k)){
      e.preventDefault();finishText();send('shortcut',{key:k,shift:e.shiftKey});return;
    }
    if(editing&&k==='escape'){finishText();select(null);e.preventDefault();}
    if(editing&&selected&&k==='delete'&&!editingText){
      send('operation',{op:{type:'delete',id:selected.dataset.studioId}});selected.remove();select(null);e.preventDefault();
    }
    if(editing&&selected&&!editingText&&['arrowleft','arrowright','arrowup','arrowdown'].includes(k)){
      const p=props(selected),d=e.shiftKey?10:1;
      changeStyle(selected,{translate:(p.tx+(k==='arrowright'?d:k==='arrowleft'?-d:0))+'px '+(p.ty+(k==='arrowdown'?d:k==='arrowup'?-d:0))+'px'});
      e.preventDefault();e.stopImmediatePropagation();
    }
  },true);
  window.addEventListener('message',e=>{
    const m=e.data;if(e.source!==parent||!m||m.channel!==channel)return;
    if(m.type==='go'){location.hash='#'+Math.max(1,Math.min(slides().length,Number(m.slide)||1));}
    if(m.type==='step'){document.querySelector(m.direction>0?'#next':'#prev')?.click();}
    if(m.type==='style'&&editing&&selected)changeStyle(selected,m.styles);
    if(m.type==='svg_text'&&editing&&selected?.tagName.toLowerCase()==='text'){
      selected.textContent=String(m.text||'').slice(0,2000);
      send('operation',{op:{type:'text',id:selected.dataset.studioId,text:selected.textContent}});
      draw();
    }
    if(m.type==='duplicate'&&editing&&selected)send('operation',{op:{type:'duplicate',id:selected.dataset.studioId,nonce:m.nonce}});
    if(m.type==='delete'&&editing&&selected){send('operation',{op:{type:'delete',id:selected.dataset.studioId}});selected.remove();select(null);}
    if(m.type==='replace'&&editing&&canReplace(selected)){
      const p=props(selected);
      send('operation',{op:{type:'replace_image',id:selected.dataset.studioId,path:m.path,width:p.width,height:p.height}});
      if(selected.tagName.toLowerCase()==='g'){
        const [x,y,width,height]=selected.dataset.imageBox.trim().split(/\s+/);
        const image=document.createElementNS('http://www.w3.org/2000/svg','image');
        for(const [key,value] of Object.entries({x,y,width,height,preserveAspectRatio:'xMidYMid meet',href:new URL(m.path,document.baseURI).href}))image.setAttribute(key,value);
        selected.replaceChildren(image);draw();return;
      }
      if(selected.tagName.toLowerCase()!=='img'){
        const img=document.createElement('img');img.dataset.studioId=selected.dataset.studioId;
        img.className=selected.getAttribute('class')||'';img.style.cssText=selected.getAttribute('style')||'';
        img.style.width=p.width+'px';img.style.height=p.height+'px';selected.replaceWith(img);select(img);
      }
      selected.src=new URL(m.path,document.baseURI).href;
      selected.style.width=p.width+'px';selected.style.height=p.height+'px';selected.style.objectFit='contain';
      draw();
    }
    if(m.type==='finish')finishText();
  });
  window.addEventListener('resize',draw);window.addEventListener('scroll',draw,true);
  function thumbnails(){
    // Render a static first step, including slides hidden by the running deck.
    const style=document.createElement('style');
    style.textContent=Array.from(document.querySelectorAll('style'),node=>
      node.textContent.replace(/@font-face\s*\{[^}]*\}/gi,'')).join('\n')+
      '#deck{position:relative!important;inset:auto!important;transform:none!important;zoom:1!important;'+
      'font:400 18px/1.35 Arial,sans-serif;color:var(--ink)}*{animation:none!important;transition:none!important}';
    const xml=new XMLSerializer();
    const refs=[];
    const thumbs=slides().map(slide=>{
      const clone=slide.cloneNode(true);
      clone.hidden=false;
      clone.classList.add('is-current');
      clone.dataset.currentStep='0';
      clone.querySelectorAll('script,iframe,object,embed').forEach(node=>node.remove());
      clone.querySelectorAll('[data-from],[data-until]').forEach(node=>{
        const hidden=Number(node.dataset.from)>0;
        node.classList.toggle('phase-off',hidden);
        node.classList.remove('phase-entering');
        node.setAttribute('aria-hidden',String(hidden));
        node.toggleAttribute('inert',hidden);
      });
      // An SVG used as an img cannot load nested files. The parent resolves
      // local assets within this render's media directory before display.
      clone.querySelectorAll('img,image').forEach(node=>{
        const attr=node.localName==='img'?'src':'href';
        const ref=node.getAttribute(attr)||node.getAttribute('xlink:href');
        if(!ref||ref.startsWith('data:'))return;
        node.removeAttribute('srcset');
        node.removeAttribute('xlink:href');
        if(!refs.includes(ref))refs.push(ref);
        node.setAttribute(attr,'studio-asset:'+refs.indexOf(ref));
      });
      const heading=clone.querySelector('h1,h2')?.cloneNode(true);
      heading?.querySelectorAll('br').forEach(br=>br.replaceWith(' '));
      const title=heading?.textContent.trim()||slide.dataset.title;
      return {id:slide.dataset.studioId,title,body:xml.serializeToString(clone)};
    });
    send('thumbnails',{thumbs,refs,style:xml.serializeToString(style),base:document.baseURI});
  }
  async function checkPreview(){
    if(!Array.isArray(window.__studioErrors))return;
    const problems=[];
    if(!navigationReady||!slides().length||!document.querySelector('#prev')||!document.querySelector('#next'))
      problems.push('Навигация слайдов не запустилась');
    const urls=new Set();
    document.querySelectorAll('img,svg image').forEach(el=>{
      const src=el.getAttribute('src')||el.getAttribute('href')||el.getAttribute('xlink:href');
      if(src&&!src.startsWith('#'))try{urls.add(new URL(src,document.baseURI).href);}catch{problems.push('Некорректная ссылка на изображение');}
    });
    document.querySelectorAll('svg use').forEach(el=>{
      const ref=el.getAttribute('href')||el.getAttribute('xlink:href')||'';
      if(ref.startsWith('#')&&!document.getElementById(ref.slice(1)))problems.push('Не найдена ссылка '+ref);
    });
    await Promise.all([...urls].map(src=>new Promise(resolve=>{
      const img=new Image(), timer=setTimeout(()=>{problems.push('Изображение не загрузилось');resolve();},8000);
      img.onload=()=>{clearTimeout(timer);resolve();};
      img.onerror=()=>{clearTimeout(timer);problems.push('Изображение не загрузилось');resolve();};
      img.src=src;
    })));
    if(window.__studioErrors.length)problems.push('Ошибка сценария или ресурса');
    send('preview_health',{ok:!problems.length,problems:[...new Set(problems)]});
  }
  function ready(){
    total=slides().length;state();send('ready');
    if(editing||Array.isArray(window.__studioErrors))thumbnails();
    if(!editing)checkPreview();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',ready,{once:true});else ready();
})();
