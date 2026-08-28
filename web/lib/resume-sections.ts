export type ResumeSection={title:string;body:string};
export type ResumeEntryFields={title:string;content:string};
export type ResumeFragmentLocator={kind:"section"|"entry";sectionTitle:string;originalText:string};
export type ResumeFragmentReplacement={status:"replaced"|"not_found"|"unchanged";resume:string};

export const standardResumeSections=["核心优势","专业技能","工作经历","项目经历","校园经历","教育背景","荣誉奖项"];

export function parseResumeSections(markdown:string):{preamble:string;sections:ResumeSection[]}{
  const pattern=/^##\s+(.+)$/gm,matches=[...markdown.matchAll(pattern)];
  if(!matches.length)return {preamble:markdown.trim(),sections:[]};
  const preamble=markdown.slice(0,matches[0].index).trim();
  const sections=matches.map((match,index)=>{
    const start=(match.index||0)+match[0].length;
    const end=index+1<matches.length?(matches[index+1].index||markdown.length):markdown.length;
    return {title:match[1].trim(),body:markdown.slice(start,end).trim()};
  });
  return {preamble,sections};
}

export function composeResumeSections(preamble:string,sections:ResumeSection[]){
  return [preamble.trim(),...sections.map(section=>`## ${section.title}\n\n${section.body.trim()}`.trim())].filter(Boolean).join("\n\n").trim();
}

export function moveResumeSection(markdown:string,index:number,direction:-1|1){
  const parsed=parseResumeSections(markdown),target=index+direction;
  if(index<0||index>=parsed.sections.length||target<0||target>=parsed.sections.length)return markdown;
  const sections=[...parsed.sections],[section]=sections.splice(index,1);
  sections.splice(target,0,section);
  return composeResumeSections(parsed.preamble,sections);
}

export function removeResumeSection(markdown:string,index:number):{resume:string;section:ResumeSection|null}{
  const parsed=parseResumeSections(markdown);
  if(index<0||index>=parsed.sections.length)return {resume:markdown,section:null};
  const sections=[...parsed.sections],[section]=sections.splice(index,1);
  return {resume:composeResumeSections(parsed.preamble,sections),section};
}

export function appendResumeSection(markdown:string,section:ResumeSection){
  const parsed=parseResumeSections(markdown);
  return composeResumeSections(parsed.preamble,[...parsed.sections,section]);
}

export function resumeSectionPreview(body:string){
  const text=body.split(/\r?\n/).map(line=>line.replace(/^[-*+]\s+/,"").replaceAll("**","").trim()).filter(Boolean).slice(0,2).join("；");
  return text||"当前模块暂无内容";
}

const entryHeadingPattern=/^(?:###\s+.+|\*\*.+\*\*)\s*$/;

export function isEntrySection(title:string){
  return /(工作|实习|项目|校园|教育|实践|志愿|荣誉|获奖).*?(经历|背景|奖项)?$/.test(title.trim());
}

export function parseResumeEntries(body:string):string[]{
  const value=body.trim();
  if(!value)return [];
  const lines=value.split(/\r?\n/),headingIndexes=lines.map((line,index)=>entryHeadingPattern.test(line.trim())?index:-1).filter(index=>index>=0);
  if(!headingIndexes.length)return [value];
  const starts=[...headingIndexes];
  if(starts[0]>0)starts[0]=0;
  return starts.map((start,index)=>lines.slice(start,index+1<starts.length?starts[index+1]:lines.length).join("\n").trim()).filter(Boolean);
}

export function composeResumeEntries(entries:string[]){
  return entries.map(entry=>entry.trim()).filter(Boolean).join("\n\n");
}

export function resumeEntryFields(entry:string):ResumeEntryFields{
  const lines=entry.trim().split(/\r?\n/),first=(lines[0]||"").trim();
  if(/^###\s+/.test(first))return {title:first.replace(/^###\s+/,"").trim(),content:lines.slice(1).join("\n").trim()};
  if(/^\*\*.+\*\*$/.test(first))return {title:first.slice(2,-2).trim(),content:lines.slice(1).join("\n").trim()};
  return {title:"",content:entry.trim()};
}

export function composeResumeEntry(title:string,content:string){
  return [title.trim()?`**${title.trim()}**`:"",content.trim()].filter(Boolean).join("\n\n");
}

export function createResumeEntry(title:string,content:string){
  const bullets=content.split(/\r?\n/).map(line=>line.trim()).filter(Boolean).map(line=>/^[-*+]\s+/.test(line)?line:`- ${line}`).join("\n");
  return composeResumeEntry(title,bullets);
}

export function updateResumeSectionBody(markdown:string,sectionIndex:number,body:string){
  const parsed=parseResumeSections(markdown);
  if(sectionIndex<0||sectionIndex>=parsed.sections.length)return markdown;
  const sections=parsed.sections.map((section,index)=>index===sectionIndex?{...section,body}:section);
  return composeResumeSections(parsed.preamble,sections);
}

export function updateResumeEntry(markdown:string,sectionIndex:number,entryIndex:number,entry:string){
  const parsed=parseResumeSections(markdown),section=parsed.sections[sectionIndex];
  if(!section)return markdown;
  const entries=parseResumeEntries(section.body);
  if(entryIndex<0||entryIndex>=entries.length)return markdown;
  entries[entryIndex]=entry;
  return updateResumeSectionBody(markdown,sectionIndex,composeResumeEntries(entries));
}

export function replaceResumeFragment(markdown:string,locator:ResumeFragmentLocator,replacement:string):ResumeFragmentReplacement{
  const parsed=parseResumeSections(markdown),expected=locator.originalText.trim(),nextText=replacement.trim();
  const sectionIndex=parsed.sections.findIndex(section=>section.title===locator.sectionTitle&&(
    locator.kind==="section"?section.body.trim()===expected:parseResumeEntries(section.body).some(entry=>entry.trim()===expected)
  ));
  if(sectionIndex<0)return {status:"not_found",resume:markdown};
  if(nextText===expected)return {status:"unchanged",resume:markdown};
  if(locator.kind==="section")return {status:"replaced",resume:updateResumeSectionBody(markdown,sectionIndex,nextText)};
  const entries=parseResumeEntries(parsed.sections[sectionIndex].body),entryIndex=entries.findIndex(entry=>entry.trim()===expected);
  if(entryIndex<0)return {status:"not_found",resume:markdown};
  return {status:"replaced",resume:updateResumeEntry(markdown,sectionIndex,entryIndex,nextText)};
}

export function moveResumeEntry(markdown:string,sectionIndex:number,entryIndex:number,direction:-1|1){
  const parsed=parseResumeSections(markdown),section=parsed.sections[sectionIndex];
  if(!section)return markdown;
  const entries=parseResumeEntries(section.body),target=entryIndex+direction;
  if(entryIndex<0||entryIndex>=entries.length||target<0||target>=entries.length)return markdown;
  const [entry]=entries.splice(entryIndex,1);entries.splice(target,0,entry);
  return updateResumeSectionBody(markdown,sectionIndex,composeResumeEntries(entries));
}

export function removeResumeEntry(markdown:string,sectionIndex:number,entryIndex:number):{resume:string;entry:string|null}{
  const parsed=parseResumeSections(markdown),section=parsed.sections[sectionIndex];
  if(!section)return {resume:markdown,entry:null};
  const entries=parseResumeEntries(section.body);
  if(entries.length<=1||entryIndex<0||entryIndex>=entries.length)return {resume:markdown,entry:null};
  const [entry]=entries.splice(entryIndex,1);
  return {resume:updateResumeSectionBody(markdown,sectionIndex,composeResumeEntries(entries)),entry};
}

export function insertResumeEntry(markdown:string,sectionIndex:number,entryIndex:number,entry:string){
  const parsed=parseResumeSections(markdown),section=parsed.sections[sectionIndex];
  if(!section||!entry.trim())return markdown;
  const entries=parseResumeEntries(section.body),target=Math.max(0,Math.min(entryIndex,entries.length));
  entries.splice(target,0,entry.trim());
  return updateResumeSectionBody(markdown,sectionIndex,composeResumeEntries(entries));
}

export function appendResumeEntry(markdown:string,sectionIndex:number,entry:string){
  const parsed=parseResumeSections(markdown),section=parsed.sections[sectionIndex];
  if(!section||!entry.trim())return markdown;
  return updateResumeSectionBody(markdown,sectionIndex,composeResumeEntries([...parseResumeEntries(section.body),entry]));
}
