const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function element() {
  return {
    checked: false, value: "", hidden: false, disabled: false, options: [],
    replaceChildren(...opts) { this.options = opts; },
    add(o) { this.options.push(o); }, append() {}, removeAttribute() {}
  };
}
function context() {
  const elements = new Map();
  const document = {
    getElementById(id) { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); },
    createElement() { return element(); }
  };
  const ctx = vm.createContext({document, Option: function(text,value){this.text=text;this.value=value;this.disabled=false;}, assert});
  const app = fs.readFileSync(path.join(__dirname, "../web/app.js"), "utf8");
  // Exercise the real review functions without booting the network or event loop.
  vm.runInContext(app.split("// Events")[0] + `
    state.panel = "review";
    const creator = {username:"test", nickname:"Test creator", privacy_level_options:["SELF_ONLY","PUBLIC_TO_EVERYONE"], max_video_post_duration_sec:180, comment_disabled:false, duet_disabled:true, stitch_disabled:true};
    const draft = {id:"test", account_id:"test", status:"draft", caption:"Test", duration_seconds:10, size_bytes:2000, privacy_level:"SELF_ONLY", brand_organic:true, brand_content:false};
    function selectPrivacyAndConsent() {
      $("review-privacy").value="SELF_ONLY";
      $("review-consent").checked=true;
      refreshFormAvailability();
    }
  `, ctx);
  return ctx;
}
test("a saved or API-proposed brand disclosure is initially off; no silent clearing",()=>{
  vm.runInContext(`
    renderReview(draft, creator);
    assert.equal($("review-commercial").checked,false);
    assert.equal($("review-organic").checked,false);
    assert.equal($("review-branded").checked,false);
    assert.equal($("commercial-details").hidden,true);
    assert.equal($("commercial-suggestion").hidden,false);
    assert.match($("commercial-suggestion").textContent,/Your brand/);
    assert.equal($("commercial-no-row").hidden,false);
    selectPrivacyAndConsent();
    assert.equal($("approve-draft").disabled,true);
    assert.throws(()=>draftValid(false), /commercial disclosure/);
    assert.throws(()=>draftValid(true), /commercial disclosure/);
    $("review-no-commercial").checked=true;
    updateCommercial(); refreshFormAvailability();
    assert.equal($("approve-draft").disabled,false);
    assert.equal(draftValid(true).brand_organic,false);
    assert.equal(draftValid(true).brand_content,false);
  `,context());
});
test("manual commercial choice remains editable and keeps correct flags",()=>{
  vm.runInContext(`
    renderReview(draft, creator);
    selectPrivacyAndConsent();
    $("review-no-commercial").checked=true;
    $("review-commercial").checked=true;
    updateCommercial(); refreshFormAvailability();
    assert.equal($("review-no-commercial").checked,false);
    assert.equal($("commercial-no-row").hidden,true);
    assert.equal($("approve-draft").disabled,true);
    $("review-organic").checked=true;
    updateCommercial(); refreshFormAvailability();
    assert.equal($("approve-draft").disabled,false);
    assert.equal(draftValid(true).brand_organic,true);
    $("review-branded").checked=true;
    updateCommercial(); refreshFormAvailability();
    assert.equal($("review-privacy").value,"");
    assert.equal($("review-privacy").options.find(x=>x.value==="SELF_ONLY").disabled,true);
    assert.equal($("approve-draft").disabled,true);
  `,context());
});
test("new organic-free drafts stay off; approved and published details retain recorded choices",()=>{
  vm.runInContext(`
    renderReview({...draft,brand_organic:false,brand_content:false},creator);
    assert.equal($("review-commercial").checked,false);
    assert.equal($("commercial-suggestion").hidden,true);
    assert.equal($("commercial-no-row").hidden,true);
    selectPrivacyAndConsent();
    assert.equal($("approve-draft").disabled,false);
    for(const status of ["approved","published"]) {
      renderReview({...draft,status},creator);
      assert.equal($("review-commercial").checked,true);
      assert.equal($("review-commercial").disabled,true);
      assert.equal($("review-organic").checked,true);
      assert.equal($("commercial-suggestion").hidden,true);
      assert.equal($("commercial-no-row").hidden,true);
    }
  `,context());
});
