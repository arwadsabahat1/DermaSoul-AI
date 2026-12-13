/** Small, reviewed language rules. No fuzzy medical diagnosis or model download. */
const corrections: Readonly<Record<string, string>> = {
  eczma: "eczema", exzema: "eczema", psorasis: "psoriasis", psoraisis: "psoriasis",
  rosacia: "rosacea", vitilgo: "vitiligo", candidasis: "candidiasis",
  assesment: "assessment", assessement: "assessment", anlaysis: "analysis", anaylsis: "analysis",
  appointement: "appointment", appoinment: "appointment", apointment: "appointment",
  dermatoligist: "dermatologist", dermotologist: "dermatologist",
  passwrod: "password", verfiy: "verify", ingrediants: "ingredients",
  symptons: "symptoms", confidance: "confidence", plz: "please", pls: "please",
};

export function normaliseAssistantQuestion(value: string): string {
  return value.normalize("NFKC").toLowerCase().replace(/[’']/g, "")
    .replace(/[^a-z0-9]+/g, " ").trim().split(/\s+/)
    .map(word => Object.hasOwn(corrections, word) ? corrections[word] : word).join(" ")
    .replace(/\bwhats\b/g, "what is");
}
