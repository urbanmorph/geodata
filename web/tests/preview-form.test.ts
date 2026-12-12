import { describe, it, expect, beforeAll } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { submitRequired } from '../src/submit-required';
import { validateSubmission, type SubmissionInput } from '../functions/lib/validate-server';
import type { FC } from '../src/validate';

describe('preview.template.html — form gating', () => {
  let html = '';
  beforeAll(() => {
    html = readFileSync(resolve(__dirname, '..', 'preview.template.html'), 'utf8');
  });

  it('form does NOT carry novalidate (browser must enforce required fields)', () => {
    // novalidate disables HTML5 constraint validation. Without a
    // checkValidity() gate on the submit button, novalidate would let
    // users POST empty forms and only learn via a server 400. Native
    // browser validation gives inline tooltips on the offending field.
    expect(html).toMatch(/<form id="meta"(?![^>]*novalidate)/);
  });

  it('every marked field carries the required attribute', () => {
    expect(html).toMatch(/<input id="f-name"[^>]*\brequired\b/);
    expect(html).toMatch(/<select id="f-cat"[^>]*\brequired\b/);
    expect(html).toMatch(/<select id="f-lic"[^>]*\brequired\b/);
    expect(html).toMatch(/<input id="f-attr"[^>]*\brequired\b/);
    expect(html).toMatch(/<input id="f-src"[^>]*\brequired\b/);
  });

  it('hero copy emphasises dual purpose, not just "contribute"', () => {
    // Avoid making /preview read as a submit-only surface. "Contribute a
    // layer" implies one path; the page actually does view + verify +
    // optional publish. Keep the title view-first.
    // "Add a map" is the one name for contributing (owner, 2026-12-05); the H1 leads with it.
    expect(html).toContain('<h1 class="page-title">Add a map, or view and verify a geo file</h1>');
    expect(html).not.toContain('<h1 class="page-title">Contribute a layer</h1>');
  });

  it('hero sub copy makes "no upload by default" explicit', () => {
    // The previous wording — "fill in a few details" — primed users to
    // submit. Replace with copy that names the optional publish step.
    expect(html).toContain('Optionally publish it to bharatlas as an open layer');
    expect(html).not.toContain('fill in a few details');
  });
});

describe('the Contribute form shows which fields are required', () => {
  const html = readFileSync(resolve(__dirname, '..', 'preview.template.html'), 'utf8');
  // Each form field: its name (as posted) and the control's id on the page.
  const FIELDS: Record<string, string> = {
    name: 'f-name', description: 'f-desc', category: 'f-cat', license: 'f-lic', attribution: 'f-attr',
    source_url: 'f-src', data_year: 'f-vintage', contact_email: 'f-contact',
  };
  const KEY: Record<string, keyof SubmissionInput> = {
    name: 'name', description: 'description', category: 'category', license: 'license', attribution: 'attribution', source_url: 'sourceUrl',
  };
  const fc: FC = { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: [77.6, 12.97] }, properties: {} }] };
  const full = (isOriginal: boolean): SubmissionInput => ({
    turnstileToken: 'ok', ipHash: 'A', filename: 'x.geojson', bytes: 10, contentHash: 'a'.repeat(64), fc,
    name: 'Bike lanes', description: 'Lanes', category: 'transport', license: 'CC0-1.0', attribution: 'Field survey',
    sourceUrl: 'https://example.org/x', isOriginal,
  });
  const deps = { verifyCaptcha: async () => true, checkRate: async () => ({ ok: true }), findDuplicate: async () => null };

  it.each([false, true])('as /api/submit refuses them when empty (original work: %s)', async (isOriginal) => {
    for (const [field, key] of Object.entries(KEY)) {
      const r = await validateSubmission({ ...full(isOriginal), [key]: key === 'description' ? null : '' }, deps);
      expect(r.accept, field).toBe(!submitRequired(isOriginal).includes(field));
    }
  });

  it('each required field has the required attribute and a visible "required" mark in its label, hidden from screen readers', () => {
    // The page opens on "Republished from a public source".
    expect(html).toMatch(/name="is_original" value="0" checked/);
    for (const [field, id] of Object.entries(FIELDS)) {
      const need = submitRequired(false).includes(field);
      const control = html.match(new RegExp(`<(input|select|textarea) id="${id}"[^>]*>`))![0];
      expect(/\brequired\b/.test(control), field).toBe(need);
      const label = html.match(new RegExp(`<label for="${id}">[\\s\\S]*?</label>`))![0];
      expect(label.includes(`<span class="req-need" id="${id}-need" aria-hidden="true">required</span>`), field).toBe(need);
    }
  });

  it('no asterisks: the provenance choice always has an answer, so it is not marked', () => {
    expect(html).not.toContain('class="req"');
    expect(html).toMatch(/<label>Provenance<\/label>/);
  });

  it('the page sets the source field from the same list when the provenance changes', () => {
    const src = readFileSync(resolve(__dirname, '..', 'src', 'preview.ts'), 'utf8');
    expect(src).toContain('submitRequired(original)');
  });
});
