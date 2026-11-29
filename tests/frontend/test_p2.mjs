import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const frontend = fileURLToPath(new URL("../../frontend/", import.meta.url));
const require = createRequire(path.join(frontend, "package.json"));
const { createServer } = await import(pathToFileURL(require.resolve("vite")));
const server = await createServer({
  root: frontend, configFile: false, appType: "custom",
  server: { middlewareMode: true }, optimizeDeps: { noDiscovery: true },
});
try {
  const { mergeEducationLibrary, conditionSlugForArticle } = await server.ssrLoadModule("/src/constants/conditionsCatalog.ts");
  const { pickPersonalizedArticles } = await server.ssrLoadModule("/src/lib/personalizedEducation.ts");
  const custom = {
    id: "custom", title: "Vitiligo: clinic guidance", slug: "vitiligo-clinic-guide",
    category: "pigmentary", summary: "Saved custom summary", warnings: null,
    updated_at: "2026-11-18T12:00:00Z",
  };
  const library = mergeEducationLibrary([custom]);
  assert.equal(library.find((article) => article.id === custom.id).slug, custom.slug);
  assert.equal(library.filter((article) => article.id === custom.id).length, 1);
  assert.equal(library.some((article) => article.slug === "vitiligo"), false);
  assert.equal(conditionSlugForArticle(custom), "vitiligo");
  assert.equal(pickPersonalizedArticles(library, { predicted_disease: "Vitiligo" }, null).articles[0].slug, custom.slug);

  const canonical = { ...custom, id: "canonical", slug: "vitiligo", title: "Vitiligo" };
  const both = mergeEducationLibrary([custom, canonical]);
  assert.equal(both.find((article) => article.slug === "vitiligo").id, canonical.id);
  assert.equal(both.find((article) => article.id === custom.id).slug, custom.slug);
  assert.equal(conditionSlugForArticle({ slug: "unrelated-guide", title: "Skin care tips" }), "unrelated-guide");
  console.log("P2 education regression checks passed: custom routes, taxonomy metadata, personalization, and canonical articles.");
} finally {
  await server.close();
}
