const test = require("node:test");
const assert = require("node:assert");
const { find, label, isValid } = require("../issn.js");

test("находит ISSN с любым дефисом и кириллической Х", () => {
  const text = "ISSN 2307-8162; e-ISSN 0264–3561, печатный 2434-561Х и 15309312";
  assert.deepStrictEqual(find(text).map((f) => f.issn), ["2307-8162", "0264-3561", "2434-561X", "1530-9312"]);
});

test("позиции указывают на сам номер", () => {
  const [hit] = find("ISSN: 2307-8162.");
  assert.strictEqual("ISSN: 2307-8162.".slice(hit.start, hit.end), "2307-8162");
});

test("контрольная цифра отсекает годы, телефоны и страницы", () => {
  assert.deepStrictEqual(find("2019-2023, тел. 8495-1234, с. 1234-5678, 12307-81620"), []);
  assert.ok(isValid("23078162") && !isValid("23078163"));
});

test("текст значка", () => {
  assert.strictEqual(label({ vak: ["1.2.2", "2.3.5"], white_list: "in", level: 4 }), "ВАК: 1.2.2, 2.3.5 · БС: ур. 4");
  assert.strictEqual(label({ vak: ["1", "2", "3", "4", "5"], white_list: "not_in" }), "ВАК: 1, 2, 3 +2 · нет в БС");
  assert.strictEqual(label({ vak: [], white_list: "unknown" }), "нет в ВАК · БС: нет ответа");
  assert.strictEqual(label(undefined), "нет данных");
});
