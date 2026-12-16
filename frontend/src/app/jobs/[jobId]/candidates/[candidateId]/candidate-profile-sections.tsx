import { Badge } from "../../../../components";

type ResumeSectionItem = { text?: string; source_text?: string; page_number?: number | null; canonical_name?: string; evidence_status?: string };
type StructuredResume = { skills?: ResumeSectionItem[]; work_experience?: ResumeSectionItem[]; internships?: ResumeSectionItem[]; education?: ResumeSectionItem[]; projects?: ResumeSectionItem[]; certifications?: ResumeSectionItem[] };
type AnalysisEvidence = { unresolved_requirements?: { negative_evidence?: { skill?: string }[] }[] };

export default function CandidateProfileSections({ structured, analysis }: { structured: StructuredResume | null; analysis: AnalysisEvidence | null }) {
  const negatives = new Set<string>((analysis?.unresolved_requirements ?? []).flatMap((requirement) => (requirement.negative_evidence ?? []).map((item) => String(item.skill))));
  const skills = structured?.skills ?? [];
  return <>
    <section id="overview" className="panel profile-overview-card">
      <div className="panel-heading"><div><p className="eyebrow">RESUME OVERVIEW</p><h2>Information organized from the document</h2><p>These are source mentions, not verified qualifications. Open the original passages before making a decision.</p></div></div>
      <div id="skills" className="profile-skill-list">{skills.length ? skills.map((skill, index) => { const name = skill.canonical_name || skill.text || "Unlabeled skill"; const negated = negatives.has(String(skill.canonical_name)); return <span className="profile-skill-chip" key={`${name}-${index}`}><b>{name}</b><Badge tone={negated ? "amber" : "gray"}>{negated ? "Negated wording · review" : "Mention in resume"}</Badge></span>; }) : <div className="empty-inline">Skill mentions aren’t available from the structured resume yet.</div>}</div>
      <p className="footnote">A mention by itself does not show skill level, recency, or proficiency.</p>
    </section>
    <ResumeSection id="experience" title="Experience" items={structured?.work_experience} />
    <ResumeSection id="internships" title="Internships" items={structured?.internships} />
    <ResumeSection id="education" title="Education" items={structured?.education} />
    <ResumeSection id="projects" title="Projects" items={structured?.projects} />
    <ResumeSection id="certifications" title="Certifications" items={structured?.certifications} />
  </>;
}

function ResumeSection({ id, title, items }: { id: string; title: string; items?: ResumeSectionItem[] }) {
  return <section id={id} className="panel resume-section-card"><div className="panel-heading"><div><h2>{title}</h2><p>Text grouped from the resume; review its source passage.</p></div><span className="badge gray">{items?.length ?? 0}</span></div>{items?.length ? <ul>{items.map((item, index) => <li key={`${item.page_number}-${index}`}><p>{item.text || item.source_text || "Source text unavailable"}</p><small>{item.page_number ? `Page ${item.page_number}` : "Page unavailable"} · {item.evidence_status || "Source text"}</small></li>)}</ul> : <div className="empty-inline">No {title.toLowerCase()} entries were identified in the structured resume. This may reflect missing or unrecognized document text.</div>}</section>;
}
