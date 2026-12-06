import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Markdown } from "./md";

describe("Markdown", () => {
  it("renders bold, italics, lists and line breaks", () => {
    const html = renderToStaticMarkup(<Markdown text={"*Tagline*\n\n**Size:** small  \n**Speed:** 30\n\n- one\n- **two**"} />);
    expect(html).toBe(
      '<div class="md"><p><em>Tagline</em></p><p><strong>Size:</strong> small<br/><strong>Speed:</strong> 30</p><ul><li>one</li><li><strong>two</strong></li></ul></div>',
    );
  });

  it("never turns model text into markup", () => {
    const html = renderToStaticMarkup(<Markdown text={'<img src=x onerror="alert(1)"> **hi**'} />);
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;img");
  });
});
