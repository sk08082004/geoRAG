import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const stylesheet = readFileSync(
  new URL("../app/globals.css", import.meta.url),
  "utf8",
);

const mobileStart = stylesheet.indexOf("@media (max-width: 900px)");
const mobileEnd = stylesheet.indexOf("@media (max-width: 430px)", mobileStart);
assert.notEqual(mobileStart, -1);
assert.notEqual(mobileEnd, -1);
const mobileStyles = stylesheet.slice(mobileStart, mobileEnd);

function ruleBody(css, selector) {
  const selectorStart = css.indexOf(selector);
  assert.notEqual(selectorStart, -1, `Missing CSS rule: ${selector}`);

  const openingBrace = css.indexOf("{", selectorStart);
  let depth = 0;
  for (let index = openingBrace; index < css.length; index += 1) {
    if (css[index] === "{") depth += 1;
    if (css[index] === "}") depth -= 1;
    if (depth === 0) return css.slice(openingBrace + 1, index);
  }

  assert.fail(`Unclosed CSS rule: ${selector}`);
}

for (const viewportWidth of [390, 768]) {
  test(`${viewportWidth}px document mode uses one full-width mobile column`, () => {
    assert.ok(viewportWidth <= 900);

    const documentMode = ruleBody(
      mobileStyles,
      ".research-layout.document-mode",
    );
    const tabs = ruleBody(
      mobileStyles,
      ".research-layout.document-mode .mobile-panel-tabs",
    );
    assert.match(documentMode, /grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    assert.match(tabs, /grid-column:\s*1\s*\/\s*-1/);
    assert.match(
      mobileStyles,
      /\n\s*\.research-layout\.document-mode \.chat-panel\s*\{\s*grid-column:\s*1\s*;/s,
    );
    assert.match(
      mobileStyles,
      /\.research-layout\.document-mode \.pdf-workspace,\s*\.research-layout\.document-mode \.chat-panel\s*\{\s*display:\s*none/s,
    );
    assert.match(
      mobileStyles,
      /\.research-layout\.document-mode \.pdf-workspace\.mobile-panel-active,\s*\.research-layout\.document-mode \.chat-panel\.mobile-panel-active\s*\{\s*display:\s*flex/s,
    );
  });
}

test("normal research remains a single-column layout", () => {
  const baseLayout = ruleBody(stylesheet, ".research-layout");
  const mobileLayout = ruleBody(mobileStyles, ".research-layout");

  assert.match(baseLayout, /grid-template-columns:\s*minmax\(0,\s*1fr\)/);
  assert.match(mobileLayout, /grid-template-columns:\s*minmax\(0,\s*1fr\)/);
});

test("desktop document mode retains its two-column layout", () => {
  const desktopLayout = ruleBody(
    stylesheet,
    ".research-layout.document-mode",
  );

  assert.match(
    desktopLayout,
    /grid-template-columns:\s*minmax\(0,\s*1fr\)\s*clamp\(330px,\s*29vw,\s*410px\)/,
  );
});
