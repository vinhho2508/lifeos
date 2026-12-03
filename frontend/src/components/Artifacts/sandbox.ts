/**
 * Sandboxing for HTML artifacts (specs/004-artifacts, "Security notes").
 *
 * Artifact HTML may be written by the agent from untrusted web content, so it runs in an
 * iframe with an opaque origin (sandbox without allow-same-origin: no access to the app's
 * token, cookies or DOM) under a CSP that only lets scripts/styles load from a few CDNs and
 * blocks fetch/XHR/beacons and form posts.
 */

export const IFRAME_SANDBOX = 'allow-scripts'

const CDNS = 'https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com'

export const ARTIFACT_CSP = [
  "default-src 'none'",
  `script-src 'unsafe-inline' 'unsafe-eval' ${CDNS}`,
  `style-src 'unsafe-inline' ${CDNS} https://fonts.googleapis.com`,
  'font-src https://fonts.gstatic.com data:',
  'img-src data: blob: https:',
  'media-src data: blob:',
  "connect-src 'none'",
  "form-action 'none'",
  "base-uri 'none'",
].join('; ')

const META = `<meta http-equiv="Content-Security-Policy" content="${ARTIFACT_CSP}">`

// Only a doctype at the very start may stay in front of the policy.
const LEADING_DOCTYPE = /^\uFEFF?\s*<!doctype[^>]*>/i

/**
 * The document to put in the iframe's srcdoc: the CSP <meta> goes first.
 *
 * It is never placed after a "<head>" found by searching, because that tag could sit inside
 * a comment or script (`<!-- <head> -->`) and the policy would then never apply. A <meta>
 * before any other markup is moved into the implicit <head> by the HTML parser, and a CSP
 * the artifact declares itself can only make the policy stricter.
 */
export function sandboxedDocument(html: string): string {
  const doctype = html.match(LEADING_DOCTYPE)
  if (doctype) {
    return doctype[0] + META + html.slice(doctype[0].length)
  }
  return '<!DOCTYPE html>' + META + html
}
