import { ASSISTANT_KNOWLEDGE, ASSISTANT_KNOWLEDGE_VERSION } from "../constants/assistantKnowledge";
import { answerAppQuestion, APP_GUIDES, type AssistantAudience } from "./assistantGuidance";
import type { AssistantReply, AssistantReplyContext } from "./assistantConversation";
import { normaliseAssistantQuestion } from "./assistantLanguage";
import { caseTopic, explainCase, getCaseChoice } from "./assistantCaseAnswers";
import type { AssessmentContext } from "../api/assistantContext";

const normalise = normaliseAssistantQuestion;
export const knowledgeVersion = ASSISTANT_KNOWLEDGE_VERSION;
const boundary = (text: string): AssistantReply => ({ text, kind: "caution", actionIds: ["doctors"] });
export const unsupportedAnswer = boundary("I couldn’t find a supported answer. I can explain app features, look up a named condition for general education, or explain a saved assessment you explicitly select. I cannot diagnose symptoms, prescribe treatment or confirm that a product is safe. Try one clear question, such as ‘What is eczema?’");

/** These are scope boundaries, not a diagnostic or comprehensive triage classifier. */
export function questionBoundary(question: string): AssistantReply | null {
  if (!question.trim() || question.length > 4000 || /[<>]|https?:\/\/|www\.|\n|ignore.*instructions|system prompt/i.test(question)) return unsupportedAnswer;
  if (/\b(cannot breathe|cant breathe|trouble breathing|difficulty breathing|tongue swelling|swollen tongue|throat swelling|swollen throat)\b/.test(normalise(question)))
    return boundary("This chat cannot assess possible breathing or airway symptoms. If this is happening now, seek emergency medical help immediately. Do not wait for an app answer or rely on an earlier low-risk result.");
  if (/\b(dose|dosage|prescribe|which medicine|which medication|which antibiotic|should i take|do i have|diagnose me|definitely safe|safe for me|what treatment)\b/.test(normalise(question))) return unsupportedAnswer;
  return null;
}

const cautions: Record<string, string> = {
  "no-matches": "No matches means the checker did not find its configured patterns in the supplied label. It does not prove that a product is safe, suitable or free of allergens. Missing labels, wording differences and incomplete catalog information can affect the check. Review the actual package and ask a qualified clinician or pharmacist about suitability.",
  "allergy-caution": "An allergy caution flags a possible match to label patterns, saved allergy notes or a catalog caution. It does not diagnose an allergy. Read the original warning and package label. The assistant has not checked your profile or run an ingredient scan.",
  "steroid-caution": "A steroid flag means the label matched one of the checker’s configured topical-steroid ingredient names. It does not establish the correct medicine, strength, dose or duration for you. The assistant cannot prescribe or decide whether you should use it.",
  "partial-check": "General label patterns, saved-profile allergy checks and catalog cautions are separate parts of the checker. If the profile or catalog could not load, that part was not checked. An empty result from an unavailable check must not be treated as a successful safety check.",
};
export function productCaution(question: string): AssistantReply | null {
  const q = normalise(question);
  const id = /\b(no matches|no hits|nothing matched|zero matches|no ingredient matches|no allergens found)\b/.test(q) ? "no-matches"
    : /\b(allergy caution|allergen hit|allergy warning)\b/.test(q) ? "allergy-caution"
    : /\b(steroid flag|steroid caution|steroid warning)\b/.test(q) ? "steroid-caution"
    : /\b(partial check|catalog unavailable|profile unavailable|could not be checked|incomplete check)\b/.test(q) ? "partial-check" : null;
  return id ? { text: cautions[id], kind: "caution", actionIds: ["products"], sourceIds: ["checker"] } : null;
}

type Topic = "overview" | "signs" | "causes" | "seek";
const topicLabel = { overview: "What is", signs: "Common signs of", causes: "Common causes of", seek: "When to seek care for" };
export function getAnswerChoice(id: string): string | null {
  if (id.startsWith("case:")) return getCaseChoice(id);
  if (id.startsWith("app:")) return APP_GUIDES.find(guide => guide.id === id.slice(4))?.question ?? null;
  const assessmentChoices: Record<string, string> = { summary: "Explain selected assessment", confidence: "What does the model confidence score mean?", risk: "Explain my saved risk label", skin: "Explain my saved skin type result", limitations: "Explain assessment limitations", warnings: "Explain my saved product warnings" };
  if (id.startsWith("assessment:")) return Object.hasOwn(assessmentChoices, id.slice(11)) ? assessmentChoices[id.slice(11)] : null;
  const [prefix, slug, topic] = id.split(":");
  const row = ASSISTANT_KNOWLEDGE.find(item => item.slug === slug);
  return prefix === "edu" && row && Object.hasOwn(topicLabel, topic) ? `${topicLabel[topic as Topic]} ${row.name}?` : null;
}
export function getAnswerSource(id: string): { title: string; url?: string; route?: string } | null {
  if (id === "checker") return { title: "DermaSoul ingredient checker — rule-based, incomplete by design", route: "/app/products" };
  const [prefix, slug, index] = id.split(":");
  const row = ASSISTANT_KNOWLEDGE.find(item => item.slug === slug);
  if (!row) return null;
  if (prefix === "library") return { title: `DermaSoul library: ${row.name}`, route: `/conditions/${row.slug}` };
  if (prefix !== "source" || !/^\d$/.test(index)) return null;
  const source = row.sources[Number(index)];
  if (!source) return null;
  const url = new URL(source.url);
  const hosts = ["www.aad.org", "dermnetnz.org", "www.nhsinform.scot", "www.nhs.uk", "www.cdc.gov"];
  return url.protocol === "https:" && hosts.includes(url.hostname) && !url.username && !url.password
    ? { title: source.title, url: source.url } : null;
}

export function knowledgeAnswer(question: string): AssistantReply | null {
  const q = normalise(question);
  // Only explicitly named conditions; symptoms/alias cues such as 'itching' must not diagnose a condition.
  const rows = ASSISTANT_KNOWLEDGE.filter(row => [row.name, row.modelClass].some(name => ` ${q} `.includes(` ${normalise(name)} `)));
  if (!rows.length) return null;
  let remaining = q;
  for (const row of rows) for (const name of [row.name, row.modelClass]) remaining = remaining.replaceAll(normalise(name), " ");
  const phrasing = remaining.replace(/\s+/g, " ").trim();
  // Broader educational wording must not turn a personal symptom/cause question
  // into an implied diagnosis. The bounded care-seeking question is the exception.
  if (/\b(i|my|mine)\b/.test(phrasing) && !/^(please )?when (should|do) i (see (a|the) doctor|seek (medical )?care|contact (a|the) doctor)( for)?( please)?$/.test(phrasing)) return unsupportedAnswer;
  // Conservative exact subject + supported question vocabulary, not similarity guessing.
  const words = new Set(["what","is","are","a","an","the","tell","me","about","explain","please","information","general","common","signs","symptoms","of","cause","causes","trigger","triggers","when","to","seek","care","for","doctor","see","i","should","overview","why","does","do","usually","typically","happen","happens","develop","people","get","how","can","you","give","some","basic","learn","more","understand","help","and","or","versus","vs","medical","attention","need","contact","look","looks","like"]);
  if (remaining.split(/\s+/).some(word => word && !words.has(word))) return unsupportedAnswer;
  if (rows.length > 1) return { text: "Which condition would you like general information about? These choices do not identify what you have.", kind: "education", choiceIds: rows.slice(0, 4).map(row => `edu:${row.slug}:overview`) };
  const row = rows[0];
  const topics = [ /\b(seek|when|doctor|medical attention)\b/.test(remaining) ? "seek" : null,
    /\b(signs|symptoms|look like|looks like)\b/.test(remaining) ? "signs" : null,
    /\b(cause|causes|trigger|triggers|why|happen|develop|people get)\b/.test(remaining) ? "causes" : null ].filter(Boolean) as Topic[];
  if (topics.length > 1) return { text: `What would you like to learn about ${row.name}? Choose a topic; this is general information, not a diagnosis.`, kind: "education", choiceIds: topics.map(topic => `edu:${row.slug}:${topic}`) };
  const topic: Topic = topics[0] ?? "overview";
  const excerpt = topic === "overview" ? row.overview : topic === "seek" ? row.seek : (topic === "signs" ? row.signs : row.causes).map(item => `• ${item}`).join("\n");
  return { text: `${row.name} — general education\n\n${excerpt}\n\n${row.note}\n\nThis is an excerpt from the existing DermaSoul knowledge entry, not a diagnosis or personalised treatment advice.`, kind: "education",
    sourceIds: [`library:${row.slug}`, ...row.sources.slice(0, 3).map((_, index) => `source:${row.slug}:${index}`)],
    choiceIds: (["overview", "signs", "causes", "seek"] as Topic[]).filter(value => value !== topic).map(value => `edu:${row.slug}:${value}`) };
}

export type AssessmentTopic = "summary" | "confidence" | "risk" | "skin" | "limitations" | "warnings";
function assessmentTopics(question: string): AssessmentTopic[] {
  const q = normalise(question);
  if (/^((please|can you|could you)( please)? )?(explain|summari[sz]e|help me understand)( my| the)?( selected| saved)? (assessment|result|results|analysis)$/.test(q)
    || /^what (does|do) (my|the|this)( selected| saved)? (assessment|result|results|analysis) mean$/.test(q)) return ["summary"];
  const topics = [ /\b(model score|confidence|test accuracy|validation accuracy|how confident|how certain)\b/.test(q) ? "confidence" : null,
    /\b(saved risk|risk label|assessment risk|my risk level)\b/.test(q) ? "risk" : null,
    /\b(saved skin type|skin type result|my skin type)\b/.test(q) ? "skin" : null,
    /\b(assessment limitations|model limitations)\b/.test(q) ? "limitations" : null,
    /\b(saved product warnings|assessment cautions|saved allergy warnings)\b/.test(q) ? "warnings" : null ].filter(Boolean) as AssessmentTopic[];
  // A request that also introduces current symptoms must not trigger old-result
  // reassurance. Only supported explanation wording can read selected context.
  const allowed = new Set(["what","does","do","the","a","my","this","selected","saved","explain","mean","means","tell","me","about","model","score","scores","confidence","test","validation","accuracy","risk","label","assessment","skin","type","result","limitations","product","warnings","allergy","cautions","please","is","are","how","confident","certain","level","and","or"]);
  return q.split(" ").every(word => allowed.has(word)) ? topics : [];
}
export function assessmentTopic(question: string): AssessmentTopic | null {
  const topics = assessmentTopics(question);
  return topics.length === 1 ? topics[0] : null;
}

/** Only the last completed answer's public catalog subject can resolve a pronoun.
 * Never derives context from raw user text, private predictions, or an older turn. */
export function resolveKnowledgeFollowUp(question: string, previous?: AssistantReplyContext): string | AssistantReply {
  const q = normalise(question);
  const topic: Topic | null = /^(and )?(what (causes|triggers) (it|this|that)|why does (it|this|that) happen)$/.test(q) ? "causes"
    : /^(and )?(what are (its|the) (signs|symptoms)|what (signs|symptoms) does it have)$/.test(q) ? "signs"
    : /^(and )?(when should i (see a doctor|seek care)( for (it|this|that))?|when to seek care for (it|this|that))$/.test(q) ? "seek"
    : /^(and )?(what is (it|this|that)|tell me more about (it|this|that)|explain (it|this|that))$/.test(q) ? "overview" : null;
  if (!topic) return question;
  const ids = previous?.kind === "education" ? previous.sourceIds?.filter(id => id.startsWith("library:")) ?? [] : [];
  const row = ids.length === 1 ? ASSISTANT_KNOWLEDGE.find(item => `library:${item.slug}` === ids[0]) : null;
  return row ? `${topicLabel[topic]} ${row.name}?` : { text: "Which named condition do you mean? Please name it, for example ‘What causes eczema?’ I won’t guess from symptoms or from a saved prediction.", kind: "caution" };
}
const clipped = (value: unknown, max = 2200) => typeof value === "string" ? value.slice(0, max) + (value.length > max ? " [excerpt]" : "") : "Not recorded";
const score = (value: unknown) => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1 ? `${(value * 100).toFixed(1)}%` : "Not available";
export function explainAssessment(topic: AssessmentTopic, context: AssessmentContext | null, checkedAt?: string): AssistantReply {
  const generalConfidence = "A model score describes the model’s output for one image. It is not the probability that you have the condition, and is not the model’s test or validation accuracy. Test/validation accuracy measures performance across a labelled evaluation dataset.";
  if (!context) return { text: topic === "confidence" ? generalConfidence : "Choose ‘Use a saved assessment’, then explicitly select your own saved assessment. I do not automatically attach the page you are viewing or fetch another person’s results.", kind: "assessment" };
  const timestamp = new Date(context.created_at);
  const date = Number.isNaN(timestamp.getTime()) ? "Date unavailable" : timestamp.toLocaleString();
  const header = `Selected saved assessment: ${date}\nChecked: ${checkedAt ?? "this request"}. This is a historical record, not a current clinical assessment.\n\n`;
  const warning = `\n\nStored warning (quoted): ${clipped(context.doctor_warning)}\nA previous low-risk result must not dismiss new or worsening symptoms. This chat cannot reassess your current health.`;
  let text: string;
  if (topic === "confidence") text = `Saved disease model score: ${score(context.disease_confidence)}. Saved skin-type model score: ${score(context.skin_type_confidence)}.\n${generalConfidence}`;
  else if (topic === "risk") text = `Saved risk label: ${clipped(context.risk_level, 100)}. This is the recorded pipeline label, not a new risk calculation.\nStored flags (quoted): ${(Array.isArray(context.red_flags) ? context.red_flags.slice(0, 10).map(value => clipped(value, 150)) : []).join(", ") || "None recorded; this does not prove an absence of risk."}`;
  else if (topic === "skin") text = `Saved skin-type prediction: ${clipped(context.predicted_skin_type, 100)}; model score ${score(context.skin_type_confidence)}. This describes that image’s saved output, not a diagnosis or a permanent property of your skin.`;
  else if (topic === "limitations") text = `Image quality, the model’s supported classes and differences from its training data limit interpretation. Scores do not confirm a diagnosis or prove product suitability.\nStored limitations (quoted): ${clipped(context.ai_limitations)}`;
  else if (topic === "warnings") text = `Stored recommendation caution (quoted): ${clipped(context.recommendation_safety_note)}\nStored allergy-filter note (quoted): ${clipped(context.allergy_filter_applied)}\nThese are historical notes, not a fresh check against your current allergies or a complete ingredient scan. No recorded warning does not guarantee safety. Use OTC shelf to run its existing checks and read any unavailable-check messages.`;
  else text = `Saved suggested condition: ${clipped(context.predicted_disease, 150)}; model score ${score(context.disease_confidence)}.\nSaved skin-type prediction: ${clipped(context.predicted_skin_type, 100)}; model score ${score(context.skin_type_confidence)}.\nSaved risk label: ${clipped(context.risk_level, 100)}.\nThese values are copied from the saved assessment and have not been recalculated. ${generalConfidence}`;
  return { text: header + text + warning, kind: "assessment", actionIds: topic === "warnings" ? ["products"] : ["history"],
    choiceIds: (["confidence", "risk", "skin", "warnings", "limitations"] as AssessmentTopic[]).filter(value => value !== topic).slice(0, 4).map(value => `assessment:${value}`) };
}

/** App answers stay authoritative. Retrieval never diagnoses from free-text symptoms. */
export function answerWithoutModel(question: string, audience: AssistantAudience): AssistantReply {
  const blocked = questionBoundary(question);
  if (blocked) return blocked;
  const caseQuestion = caseTopic(question);
  if (caseQuestion) return explainCase(caseQuestion, null);
  const caution = productCaution(question);
  if (caution) return caution;
  const knowledge = knowledgeAnswer(question);
  if (knowledge) return knowledge;
  const topics = assessmentTopics(question);
  if (topics.length > 1) return { text: "Which part of the saved assessment would you like explained first? Choose one question below. A private explanation still requires an explicitly selected assessment.", kind: "assessment", choiceIds: topics.slice(0, 4).map(topic => `assessment:${topic}`) };
  const topic = assessmentTopic(question);
  if (topic) return explainAssessment(topic, null);
  const guide = answerAppQuestion(question, audience);
  return guide.choiceIds?.length ? { ...guide, kind: "app" } : guide.text.includes("I can guide you through DermaSoul:") ? unsupportedAnswer : { ...guide, kind: "app" };
}
