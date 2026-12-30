export async function researchSources(topic) {
  const params = new URLSearchParams({
    action: "query", generator: "search", gsrsearch: topic, gsrlimit: "3", gsrnamespace: "0",
    prop: "extracts", exintro: "1", explaintext: "1", exchars: "900", exlimit: "3",
    format: "json", formatversion: "2", origin: "*"
  });
  const response = await fetch("https://en.wikipedia.org/w/api.php?" + params, {
    credentials: "omit", redirect: "error", signal: AbortSignal.timeout(10000),
    headers: {"Api-User-Agent": "HorizonPlayground/1.0 (https://github.com/abhi0874/long-horizon-agent-harness)"}
  });
  if (!response.ok) throw new Error("Search unavailable");
  const data = await response.json();
  if (data.error) throw new Error("Search failed");
  return (data.query?.pages ?? [])
    .filter(page => Number.isSafeInteger(page.pageid) && page.pageid > 0 &&
      typeof page.title === "string" && page.title.trim() && page.title.length <= 200 &&
      typeof page.extract === "string" && page.extract.trim())
    .sort((a, b) => a.index - b.index).slice(0, 3)
    .map(page => ({title:page.title, extract:page.extract.slice(0,900),
      url:"https://en.wikipedia.org/?curid=" + page.pageid}));
}

export function citedAnswer(text, sources) {
  // Validate every number, including grouped citations such as [1, 2].
  const group = /\[\s*([1-3](?:\s*,\s*[1-3]){0,2})\s*\]/g;
  const references = [...text.matchAll(group)];
  const prose = text.replace(group, "").trim();
  return references.length > 0 && /\p{L}/u.test(prose) &&
    !/https?:\/\/|INSUFFICIENT|[\[\]]/i.test(prose) &&
    references.every(match => match[1].split(",").every(id => Number(id) <= sources.length));
}
