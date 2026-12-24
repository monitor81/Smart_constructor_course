// Render only the print document. The editable HTML retains the original TeX.
window.renderTheoryMath=()=>{
  const root=document.querySelector('main'), segments=[], warnings=[];
  let text='';
  const blocks=new Set(['P','DIV','LI','UL','OL','TABLE','THEAD','TBODY','TR','TH','TD',
    'H1','H2','H3','H4','BLOCKQUOTE','FIGURE','FIGCAPTION']);
  function boundary(){if(text&&!text.endsWith('\n'))text+='\n';}
  function visit(node){
    if(node.nodeType===Node.TEXT_NODE){
      if(node.length){segments.push({node,start:text.length,end:text.length+node.length});text+=node.data;}
      return;
    }
    if(node.nodeType!==Node.ELEMENT_NODE)return;
    if(node.matches('pre,code,script,style,textarea,.katex')){text+='\u0000';return;}
    if(node.tagName==='BR'){text+='\n';return;}
    const block=blocks.has(node.tagName);
    if(block)boundary();
    for(const child of node.childNodes)visit(child);
    if(block)boundary();
  }
  visit(root);
  function escaped(pos){
    let n=0;while(pos>0&&text[pos-1]==='\\'){n++;pos--;}return n%2===1;
  }
  function spanAt(start){
    if(escaped(start))return null;
    let open,close,display=false;
    if(text.startsWith('$$',start)){open=close='$$';display=true;}
    else if(text[start]==='$'){
      if(!text[start+1]||/\s/.test(text[start+1]))return null;
      const rest=text.slice(start+1), price=rest.match(/^\d+(?:[.,]\d+)?(?=\s|[.,;:!?)]|$)/);
      if(price&&!/^\s*[+*/=<>^_-]/.test(rest.slice(price[0].length)))return null;
      open=close='$';
    }else if(text.startsWith('\\(',start)){open='\\(';close='\\)';}
    else if(text.startsWith('\\[',start)){open='\\[';close='\\]';display=true;}
    else return null;
    let pos=start+open.length;
    while(pos<text.length){
      const end=text.indexOf(close,pos);if(end<0)return null;
      const body=text.slice(start+open.length,end);
      if(body.includes('\u0000')||(!display&&body.includes('\n')))return null;
      if(!escaped(end)&&body.trim()&&(open!=='$'||(!/\s$/.test(body)&&
          !/\d/.test(text[end+1]||'')&&!text.startsWith('$$',end)))){
        return {start,end:end+close.length,body,display};
      }
      pos=end+close.length;
    }
    return null;
  }
  const formulas=[];
  for(let i=0;i<text.length;i++){
    if(text[i]!=='$'&&text[i]!=='\\')continue;
    const found=spanAt(i);if(found){formulas.push(found);i=found.end-1;}
  }
  function point(offset){
    let lo=0,hi=segments.length-1;
    while(lo<=hi){
      const mid=(lo+hi)>>1,part=segments[mid];
      if(offset<part.start)hi=mid-1;
      else if(offset>=part.end)lo=mid+1;
      else return [part.node,offset-part.start];
    }
    return null;
  }
  for(let i=formulas.length-1;i>=0;i--){
    const f=formulas[i], start=point(f.start), end=point(f.end-1);
    if(!start||!end)continue;
    const element=document.createElement('span');
    element.className='math-print'+(f.display?' math-print-display':'');
    try{
      katex.render(f.body,element,{displayMode:f.display,throwOnError:true,trust:false,strict:false,maxExpand:1000,maxSize:20});
      const range=document.createRange();range.setStart(...start);range.setEnd(end[0],end[1]+1);
      range.deleteContents();range.insertNode(element);
    }catch(error){
      warnings.unshift({number:i+1,source:text.slice(f.start,f.end).slice(0,160)});
    }
  }
  // Escaped dollar signs are literal prices in print; code is left untouched.
  const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
  const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
  for(const node of nodes){
    if(node.parentElement.closest('pre,code,script,style,textarea,.math-print'))continue;
    node.data=node.data.replace(/(\\+)\$/g,(all,slashes)=>slashes.length%2?slashes.slice(1)+'$':all);
  }
  return warnings;
};
