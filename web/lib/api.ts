import type {FactItem,JdAnalysis,JdEvidenceInterviewResult,JdEvidenceTurn,LocalRevisionResult,Profile,ResumeLayoutMetrics,ResumeQualityResult,TailorResult} from "./types";
const API=process.env.NEXT_PUBLIC_API_URL||"http://127.0.0.1:8000";
async function request<T>(path:string,body:unknown):Promise<T>{
  const response=await fetch(`${API}${path}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok)throw new Error(data.detail||"请求失败，请稍后重试");
  return data as T;
}
export const generateResume=(profile:Profile)=>request<{resume_markdown:string;pending:unknown[]}>("/api/resume/generate",{answers:{name:profile.name,contact:profile.contact,target_role:profile.targetRole,education:profile.education,experience:profile.experience,project:profile.project||"无",skills:profile.skills}});
export const syncResumeFromFacts=(factMaster:FactItem[],currentResume:string)=>request<{resume_markdown:string;pending:unknown[]}>("/api/resume/regenerate-from-facts",{fact_master:factMaster,current_resume:currentResume});
export const checkResume=(resume:string,jd:string,factMaster:FactItem[],layout:ResumeLayoutMetrics)=>request<ResumeQualityResult>("/api/resume/check",{resume,jd,fact_master:factMaster,layout});
export async function exportResume(resume:string,profile:Profile,format:"docx"|"pdf"):Promise<Blob>{
  const response=await fetch(`${API}/api/resume/export/${format}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({resume,profile})});
  if(!response.ok){const data=await response.json().catch(()=>({}));throw new Error(data.detail||"简历导出失败，请稍后重试")}
  return response.blob();
}
export const analyzeJd=(resume:string,jd:string,factMaster:FactItem[])=>request<JdAnalysis>("/api/jd/analyze",{resume,jd,fact_master:factMaster});
export const evaluateJdEvidence=(resume:string,jd:string,requirement:string,question:string,answer:string,history:JdEvidenceTurn[],factMaster:FactItem[],followUpCount:number)=>request<JdEvidenceInterviewResult>("/api/jd/interview/evaluate",{resume,jd,requirement,question,answer,history,fact_master:factMaster,follow_up_count:followUpCount});
export const tailorResume=(resume:string,jd:string,instructions:string,confirmedFacts:string[],factMaster:FactItem[])=>request<TailorResult>("/api/jd/tailor",{resume,jd,instructions,confirmed_facts:confirmedFacts,fact_master:factMaster});
export const optimizeExistingResume=(resumeText:string,targetRole:string)=>request<{resume_markdown:string;pending:unknown[]}>("/api/resume/optimize-existing",{resume_text:resumeText,target_role:targetRole});
export const reviseResumeFragment=(resume:string,targetKind:"section"|"entry",targetLabel:string,targetText:string,instruction:string,factMaster:FactItem[],jd:string)=>request<LocalRevisionResult>("/api/resume/revise-fragment",{resume,target_kind:targetKind,target_label:targetLabel,target_text:targetText,instruction,fact_master:factMaster,jd});
export type ParsedDocument={text:string;filename:string;file_type:string;extraction_method:"text"|"ocr";line_count:number|null;mean_confidence:number|null};
export async function parseResume(file:File):Promise<ParsedDocument> {
  const form=new FormData();
  form.append("file",file);
  const response=await fetch(`${API}/api/resume/parse`,{method:"POST",body:form});
  const data=await response.json();
  if(!response.ok)throw new Error(data.detail||"简历读取失败，请换一种文件格式重试");
  return data;
}
