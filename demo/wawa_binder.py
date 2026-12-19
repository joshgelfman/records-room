#!/usr/bin/env python3
"""Wawa, 7140 Pines Blvd: binder.json for the current template (findings up front, records behind tabs).
Run: python3 demo/wawa_binder.py > binder.json (tools/demo_on_this_mac.sh does this). Every {R-xxxx} must be a record in room.json (the database refuses others).
Facts come from the 52 cards in the demo bundle (wawa-demo-data.tgz, sha256 c3758734...f5b5), Dec. 5, 2026 search."""
import json

TABS = {}
for t, ids in {
    'checks': ['R-0013', 'R-0014', 'R-0012', 'R-0009', 'R-0030', 'R-0035', 'R-0036', 'R-0010', 'R-0119', 'R-0120',
               'R-0305', 'R-0306', 'R-0044', 'R-0049'],
    'history': ['R-0037', 'R-0039', 'R-0040', 'R-0041', 'R-0042', 'R-0045', 'R-0023', 'R-0024', 'R-0046', 'R-0025',
                'R-0048', 'R-0026', 'R-0004', 'R-0005', 'R-0006', 'R-0007', 'R-0008', 'R-0255', 'R-0016', 'R-0017',
                'R-0018', 'R-0019', 'R-0038', 'R-0043', 'R-0027', 'R-0028', 'R-0029', 'R-0011', 'R-0015', 'R-0031',
                'R-0032', 'R-0290', 'R-0020', 'R-0295', 'R-0296', 'R-0300', 'R-0303', 'R-0304'],
}.items():
    for i in ids:
        TABS[i] = t

S = []
def sec(tab, heading, body):
    S.append({'tab': tab, 'heading': heading, 'body': body.strip()})

sec('upfront', 'The site in one paragraph', """
Wawa Florida, LLC owns Parcel B of the Pines and 72nd plat, a 73,941 sq ft corner pad at Pines Boulevard and SW 72nd Avenue in Pembroke Pines {R-0013}. It bought the pad on Nov. 12, 2024 from BP-Pines, the developer, at an implied $5.2 million {R-0017}. BP-Pines had bought it from Trinity Lutheran Church 22 months earlier at an implied $4.1 million {R-0004}. The church keeps Parcel A next door, and the two parcels share a driveway under a recorded operating agreement {R-0014}. A new Wawa store and fuel station went under construction in late 2025 {R-0296}.""")
sec('upfront', 'What matters most', """
- The plat caps Parcel B at one convenience store with 16 fueling positions and fixes right-in/right-out driveways on both streets. Anything more needs a county plat note amendment {R-0013}.
- The operating agreement with the church controls the driveway, curb cuts, signs, utilities and uses on both parcels, and binds Wawa as owner {R-0014}.
- The county road-improvement agreement is still open of record: turn lanes, a bus bay and sidewalks, backed by a $249,200 letter of credit, with no release and no assignment to Wawa {R-0012}.
- The chain of title runs through a 2022 trustee quitclaim from a dissolved church corporation. It is a recognized route and was insured, but it is the first link a careful examiner reads {R-0024}.
- No memorandum of the Wawa ground lease is recorded. A lender agreement is the only recorded proof it existed, and its dates conflict with the mortgage {R-0255}.""")
sec('upfront', 'Bottom line', """
Title is clean of money liens: every mortgage and the one tax lien on the site were released {R-0019} {R-0045} {R-0041}. The open items are paperwork and use limits, not defects: closing out the road agreement, confirming the ground lease ended, and closing the open construction notices. None blocks the store as built. Each matters to a buyer, lender or anyone planning to change the site.""")

sec('risks', 'Road work agreement still open', """
The County's agreement runs with both parcels until the road work is done and accepted. No certificate of occupancy anywhere on the plat until the work is complete, and the County can lien the whole plat, the church parcel included, if the letter of credit fails {R-0012}. Wawa's deed does not mention it, so who owes the remaining paperwork is a question for counsel {R-0017}.""")
sec('risks', 'Operating agreement limits on later changes', """
- The 11-month deadline to build the shared driveway ran out well before the 2025 site-work notices {R-0014} {R-0011}.
- Wawa granted FPL two easements on Parcel B in 2026. The agreement bars new utility easements after initial construction without consent while the Wawa lease runs {R-0305} {R-0306}.
- The church keeps a sign on Parcel B, and the use covenants run both ways {R-0014}.""")
sec('risks', 'Chain of title', """
Everything after 2022 rests on a trustee's quitclaim from the dissolved original church corporation {R-0024}, under a court order appointing the pastor as trustee {R-0046}. The court later closed the case for inactivity, which does not undo the order {R-0048}. A second quitclaim from an unrelated active corporation with the same name cleared that cloud {R-0023}.""")
sec('risks', 'Ground lease and construction notices', """
- The Wawa land lease is evidenced only by the lender agreement, which dates it March 4, 2020; the mortgage says 2022 {R-0255} {R-0006}. Whether the lease merged into Wawa's ownership in 2024 is not of record {R-0017}.
- A 2025 construction notice names BP-Pines as owner a year after Wawa took title {R-0020}. The main store-build notice has no termination of record {R-0296}.
- The playground easement amendment that freed Parcel B was signed by the dissolved church corporation's name, not the record owner {R-0049}.""")

sec('uses', 'What the records allow on Parcel B', """
- One convenience store with up to 16 fueling positions. The County Commission must amend the plat note for more pumps, a second use or a drive-through restaurant {R-0013}.
- Right-in/right-out openings only, on SW 72nd Avenue and Pines Boulevard. Full access needs a plat change and FDOT's agreement {R-0013}.
- The operating agreement's use lists and the church's consent rights apply to any change of use or new building {R-0014}.
- Nothing may be built or planted in the FPL easement strip on the west line {R-0305}.""")
sec('uses', 'What the records allow on Parcel A (church)', """
Up to 12,500 sq ft of church use under the plat cap {R-0013}. The church filed notices for a new building on Parcel A in 2024 and 2025 {R-0029} {R-0032}.""")

sec('needed', 'Still needed', """
- The Wawa ground lease and its amendments, from Wawa, BP-Pines or the 2024 title file. Settles the 2020 versus 2022 date and whether it ended at closing {R-0255}.
- Wawa's certificate of occupancy, FDOT's acceptance of the Pines Boulevard work, and the County's release of the road agreement and its letter of credit {R-0012}.
- The County's final plat approval conditions, file 015-MP-22 {R-0013}.
- The contractors' final affidavits and lien releases for the store build {R-0296} {R-0020}.
- From FPL or Wawa's surveyor: whether the 100 sq ft pad replaces or adds to the 1,257 sq ft strip {R-0306}.
- From the City: acceptance of the sewer hookup and whether a permanent sewer easement over the plaza next door was recorded {R-0010}.""")

sec('checks', 'Site checks from the record', """
- Road land: the church gave FDOT a corner clip in 1992 and a 4,756 sq ft Pines Boulevard strip in 2024, and the City a 6,112 sq ft strip along SW 72nd Avenue in 2023 {R-0035} {R-0030} {R-0009}.
- Sewer: the hookup crosses the plaza to the east under a temporary easement personal to BP-Pines; the long-term easement is not of record {R-0010}.
- Power: FPL easements on Parcel B's west line and on the plaza next door {R-0305} {R-0306} {R-0119} {R-0120}.
- Playground: the daycare playground easement on church land no longer touches Parcel B {R-0044} {R-0049}.""")
sec('studies', 'Maps and studies', """
The recorded plat is the site map of record: two sheets with the parcels, road dedications, access lines and the bus shelter easement {R-0013}. No survey, environmental report or traffic study was found in the public record.""")
sec('history', 'How the site got here', """
- 1964 to 2022: church land {R-0023} {R-0024}. Old church mortgages and a 2010 payroll tax lien were all released {R-0037} {R-0040} {R-0041} {R-0045}.
- 2022: the title was moved from the dissolved church corporation to the current one by trustee deed {R-0024} {R-0025}.
- Jan. 2023: the church sold the pad to BP-Pines, which borrowed $5 million from Valley National Bank {R-0004} {R-0006}.
- Oct. 2024: the plat and the operating agreement were recorded {R-0013} {R-0014}.
- Nov. 12, 2024: BP-Pines sold the pad to Wawa; the bank loan was paid off 27 days later {R-0017} {R-0019}.
- 2025 to 2026: demolition, store, fuel, refrigeration and sign work under construction notices {R-0295} {R-0296} {R-0300} {R-0303} {R-0304}.""")
sec('sources', 'Where these records come from', """
Every record in this binder is a public record from the Broward County Clerk's official records, searched through Dec. 5, 2026. Each one is kept byte-for-byte with its fingerprint. Records found in the searches that don't bear on the site are listed below with the reason they were set aside.""")

# Optional: extra sections built elsewhere (story maps, aerial, site plan, the independent review), as a JSON list
# of sections. A figure path in it is taken relative to that file. Each extra section may name "after": a heading
# already in the same tab to sit under; otherwise it goes at the end of its tab.
import pathlib, sys
if len(sys.argv) > 1:
    extra_file = pathlib.Path(sys.argv[1]).resolve()
    for x in json.loads(extra_file.read_text()):
        if x.get('figure'):
            x['figure']['path'] = str(extra_file.parent / x['figure']['path'])
        after = x.pop('after', None)
        idx = [i for i, s in enumerate(S) if s['tab'] == x['tab'] and s['heading'] == after]
        tail = [i for i, s in enumerate(S) if s['tab'] == x['tab']]
        S.insert((idx or tail or [len(S) - 1])[-1] + 1, x)

print(json.dumps({'tabs': TABS, 'sections': S}, indent=1))
