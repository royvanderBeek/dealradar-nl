# Test: reisdata met aantal nachten, extra vliegvelden (Corfu) en vaste dagelijkse check
import re, json, sys
src = open('test_app.py', encoding='utf-8').read()
head = src[:src.index('with sync_playwright()')] if 'with sync_playwright()' in src else None
exec(src[:src.index('def route_all')] )   # server, URL, NM, CORS
exec(src[src.index('def route_all'):src.index('\n', src.index('return route.continue_()')) if 'return route.continue_()' in src else None])
FAKE = re.search(r'FAKE = r"""(.*?)"""', src, re.S).group(1)
from playwright.sync_api import sync_playwright
ok = fail = 0
def check(name, cond, info=''):
    global ok, fail
    if cond: ok += 1; print('PASS', name)
    else: fail += 1; print('FAIL', name, info)
WF = r"""
(() => {
  const orig = window.claude.use;
  window.__w = [];
  const iso = s => s.slice(6,10)+'-'+s.slice(3,5)+'-'+s.slice(0,2);
  const leg = (f,t,d) => ({ from:f, to:t, departureTime:d, arrivalTime:d, durationSeconds:9000, stops:0, route:[f,t], segments:[{from:f,to:t,fromCity:'X',toCity:t==='TIA'?'Tirana':t==='CFU'?'Corfu':'Amsterdam',toCountry:t==='TIA'?'Albanië':t==='CFU'?'Griekenland':'Nederland',carrierName:'Wizz Air',flightNumber:'W4'+t}] });
  window.claude.use = async n => { const r = await orig(n); if (n !== 'mcp' || !r) return r;
    return { ...r, callTool: async (s, tool, input) => {
      if (s === 'Kiwi.com' && input.returnDateTo && input.departureDateTo) {
        window.__w.push(input);
        if (input.flyFrom !== 'AMS') return { payload: { itineraries: [] } };
        const out = iso(input.departureDate), mk = (back, price) => ({ id:'x'+back, tripType:'return', price, bookingUrl:'https://kiwi.com/u/t'+input.flyTo.toLowerCase()+back.slice(8), baggage:{personalItem:8,cabinBag:0,checkedBag:0}, outbound: leg('AMS', input.flyTo, out+'T07:00:00'), inbound: leg(input.flyTo, 'AMS', back+'T19:00:00') });
        // 12 nachten (past) en 5 nachten (past niet)
        const d = new Date(out+'T12:00:00'); const b12 = new Date(d.getTime()+12*864e5).toISOString().slice(0,10), b5 = new Date(d.getTime()+5*864e5).toISOString().slice(0,10);
        return { payload: { itineraries: [mk(b12, input.flyTo==='TIA'?2015:2468), mk(b5, 1500)] } };
      }
      return r.callTool(s, tool, input);
    } };
  };
})();
"""
with sync_playwright() as p:
    b = p.chromium.launch(executable_path='/usr/bin/google-chrome', headless=True, args=['--no-sandbox'])
    c = b.new_context(viewport={'width': 1280, 'height': 900}, locale='nl-NL', timezone_id='Europe/Amsterdam')
    c.route('**/*', route_all); c.add_init_script(FAKE); c.add_init_script(WF)
    pg = c.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto(URL + '#reisdata'); pg.wait_for_selector('#watchForm')
    pg.wait_for_function("CLOUD.kiwi && !state.scanning", timeout=15000)
    e = pg.evaluate
    # Formulier: nachten invullen
    for s, v in [('#wfOutFrom','2027-07-17'),('#wfOutTo','2027-08-19'),('#wfBackFrom','2027-07-27'),('#wfBackTo','2027-08-29')]:
        pg.fill(s, v); pg.dispatch_event(s, 'change')
    pg.fill('#wfMinN', '14'); pg.fill('#wfMaxN', '10'); pg.dispatch_event('#wfMaxN', 'change')
    pg.click('#wfSave')
    check('Nachten: min groter dan max geeft een fout', 'kleiner' in pg.inner_text('#wfErr'), pg.inner_text('#wfErr'))
    pg.fill('#wfMinN', '10'); pg.fill('#wfMaxN', '14'); pg.dispatch_event('#wfMaxN', 'input'); pg.dispatch_event('#wfMaxN', 'change')
    e("wfHint()")
    check('Uitleg nachten volgt het gekozen aantal (10 tot 14)', '10 tot 14 nachten' in pg.inner_text('#wfHint'), pg.inner_text('#wfHint'))
    pg.select_option('#wfDest', 'tirana')
    for _ in range(7): pg.click('#wfPlus')
    pg.fill('#wfName', 'Albanië zomer')
    pg.click('#wfSave')
    pg.wait_for_function("state.watches.length===1 && state.watches[0].lastSearch && !WBUSY.size", timeout=20000)
    w = e("state.watches[0]")
    check('Bewaard met 8 personen en 10–14 nachten', w['people'] == 8 and w['minNights'] == 10 and w['maxNights'] == 14, json.dumps(w)[:200])
    q = [x for x in e("window.__w") if x.get('max_sector_stopovers') == 0]
    check('Live zoeken stuurt nachten 10–14 en 8 volwassenen mee', q and all(x.get('nights_in_dst_from') == 10 and x.get('nights_in_dst_to') == 14 and x['adults'] == 8 for x in q), json.dumps(q[:1]))
    m = e("(()=>{const m=watchMatches(state.watches[0]); return m.exact.map(x=>({id:x.e.id,n:x.e.nights,pp:x.pp,total:x.total}))})()")
    check('Alleen reizen van 10–14 nachten tellen (5 nachten valt af)', m and all(10 <= x['n'] <= 14 for x in m), json.dumps(m)[:200])
    check('Prijs per persoon en samen klopt (2015 / 8)', any(abs(x['pp'] - 251.88) < 0.01 and abs(x['total'] - 2015) < 0.05 for x in m), json.dumps(m)[:200])
    # Extra vliegveld + vaste check via de database (zoals de dagelijkse controle het ziet)
    e("""(async()=>{ const w=state.watches[0]; w.extraCodes=['CFU']; w.priority=true; saveWatches(); await cloudSetWatch(w); })()""")
    pg.wait_for_timeout(300)
    doc = e("Object.values(window.__fake.store.watches||{})[0]")
    check('Database-document heeft nachten, extra vliegveld en vaste check', doc and doc['minNights'] == 10 and doc['maxNights'] == 14 and doc['extraCodes'] == ['CFU'] and doc['priority'] is True and 'CFU' in doc['codes'] and doc['people'] == 8, json.dumps(doc)[:300])
    e("window.__w=[]; state.watches[0].lastSearch=null; runWatchSearch(state.watches[0],{quiet:true})")
    pg.wait_for_function("state.watches[0].lastSearch && !WBUSY.size", timeout=20000)
    tos = sorted({x['flyTo'] for x in e("window.__w")})
    check('Zoekt ook naar het extra vliegveld (Corfu)', 'CFU' in tos and 'TIA' in tos, ','.join(tos))
    mc = e("watchMatches(state.watches[0]).exact.filter(x=>x.e.dest && (x.e.dest.iata==='CFU' || x.e.arr==='CFU')).length")
    check('Deals naar Corfu tellen mee bij deze reisdata', mc >= 1, str(mc))
    card = pg.inner_text('.watch')
    check('Kaart toont 10–14 nachten, Corfu en "Elke dag gecheckt"', '10–14 nachten' in card and 'Corfu' in card and 'elke dag gecheckt' in card.lower() and '8 personen' in card, card[:250].replace('\n', ' | '))
    # Bewerken houdt extra vliegveld en vaste check vast
    pg.click(f'[data-wedit="{w["id"]}"]')
    check('Bewerken vult nachten in', pg.input_value('#wfMinN') == '10' and pg.input_value('#wfMaxN') == '14')
    pg.click('#wfSave'); pg.wait_for_timeout(400)
    w2 = e("state.watches[0]")
    check('Na bewerken blijven Corfu en de vaste check bewaard', w2['extraCodes'] == ['CFU'] and w2['priority'] is True and w2['minNights'] == 10, json.dumps(w2)[:200])
    # Melding aan/uit stuurt nog steeds alle velden naar de database
    pg.click(f'[data-wnotify="{w["id"]}"]'); pg.wait_for_timeout(300)
    doc2 = e("Object.values(window.__fake.store.watches||{})[0]")
    check('Melding aan/uit wist de extra velden niet', doc2['extraCodes'] == ['CFU'] and doc2['priority'] is True and doc2['maxNights'] == 14, json.dumps(doc2)[:200])
    # Alleen heen: geen nachten-veld
    pg.click('#wfCancel') if pg.is_visible('#wfCancel') else None
    pg.click('[data-wtrip="enkel"]')
    check('Bij "Alleen heen" is het nachten-veld verborgen', not pg.is_visible('#wfNightsSet'))
    check('Geen JavaScript-fouten', not errs, '; '.join(errs[:3]))
    # Telefoon: formulier past
    c2 = b.new_context(viewport={'width': 375, 'height': 812}, locale='nl-NL', timezone_id='Europe/Amsterdam')
    c2.route('**/*', route_all); p2 = c2.new_page(); p2.goto(URL + '#reisdata'); p2.wait_for_selector('#wfMinN')
    check('Telefoon: geen horizontaal scrollen met het nachten-veld', p2.evaluate("document.documentElement.scrollWidth<=innerWidth"))
    p2.locator('#wfNightsSet').scroll_into_view_if_needed(); p2.screenshot(path='shots/v6-m-nachten.png')
    b.close()
print(f'{ok}/{ok+fail} tests geslaagd')
