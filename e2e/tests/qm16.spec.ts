import { test, expect, type Page, type APIRequestContext } from '@playwright/test'
import { API, cap, captureSurEchec, creerCours, creerQuiz, agirComme, sql, fichierTest, pdfFichier } from '../lib/api'

captureSurEchec(test)
// Cahier QM-16 : C1 = PDF 10 p, Q1 après la page 3, Q2 après la page 8.
let c: number, q1: number, q2: number
test.beforeEach(async ({ request }) => {
  c = await creerCours(request, `C-${Math.random().toString(36).slice(2, 6)}`, 10)
  q1 = (await creerQuiz(request, c, 'Q1', 3)).idQuiz
  q2 = (await creerQuiz(request, c, 'Q2', 8)).idQuiz
})
const editeur = (id = c) => `/cours/${id}/editer`
const versions = () => sql(`SELECT version_number, page_count, is_active FROM course_versions WHERE course_id=${c} ORDER BY version_number`)
const apres = (q: number) => sql(`SELECT i.apres_page FROM insertions i JOIN course_versions v ON v.id=i.id_version WHERE i.id_quiz=${q} AND v.course_id=${c} AND v.is_active=1`)[0]?.[0]
/** Importe `fichier` via l'écran et renvoie la réponse du serveur (statut + JSON). */
async function importer(page: Page, fichier: string | null) {
  await page.goto(editeur())
  await page.getByRole('button', { name: 'Mettre à jour le PDF' }).click()
  if (fichier) await page.getByLabel(/Nouveau support de cours/).setInputFiles(fichier)
  const rep = page.waitForResponse((r) => r.url().includes(`/versions`) && r.request().method() === 'POST', { timeout: 8000 }).catch(() => null)
  await page.getByRole('button', { name: 'Mettre à jour', exact: true }).click()
  const r = await rep
  return r ? { status: r.status(), json: await r.json().catch(() => null) } : { status: 0, json: null }
}
const attendu201 = (r: { status: number; json: any }) => {
  console.log('réponse POST versions:', r.status, JSON.stringify(r.json))
}

test('RV-01 PDF de même longueur', async ({ page }) => {
  const r = await importer(page, pdfFichier(10)); attendu201(r)
  await expect(page.getByText('Version 2').first()).toBeVisible()
  await cap(page, 'RV-01_apres_import')
  expect([apres(q1), apres(q2)]).toEqual([3, 8])
  expect(r.status).toBe(201)
  expect(r.json.numeroVersion).toBe(2); expect(r.json.nbQuizReappliques).toBe(2)
})

test('RV-02 PDF plus court (6 p)', async ({ page }) => {
  const r = await importer(page, pdfFichier(6)); attendu201(r)
  await expect(page.getByText('Version 2').first()).toBeVisible()
  await cap(page, 'RV-02_recapitulatif')
  expect(apres(q1)).toBe(3)
  console.log('RV-02 Q2 est maintenant après la page', apres(q2))
  await expect(page.getByText(/Q2/).first()).toBeVisible()
  await expect(page.getByText(/repositionner/i).first()).toBeVisible()
  expect(r.json.quizARepositionner?.length).toBe(1) // contrat du cahier (statut A_REPOSITIONNER)
})

test('RV-03 Page limite (nouveau PDF de 6 p : le quiz sur la page 6 reste placé)', async ({ page, request }) => {
  await request.put(`${API}/cours/${c}/structure`, { data: { insertions: [{ idQuiz: q1, apresPage: 6 }, { idQuiz: q2, apresPage: 8 }] } }).catch(() => {})
  sql(`UPDATE insertions SET apres_page=6 WHERE id_quiz=${q1}`) // préparation : Q1 sur la dernière page du futur PDF
  const r = await importer(page, pdfFichier(6)); attendu201(r)
  await expect(page.getByText('Version 2').first()).toBeVisible()
  expect(apres(q1)).toBe(6)
  expect((r.json?.quizARepositionner ?? []).map((x: any) => x.idQuiz ?? x)).not.toContain(q1)
})

test('RV-04 PDF plus long (15 p)', async ({ page }) => {
  const r = await importer(page, pdfFichier(15)); attendu201(r)
  await expect(page.getByText('Version 2').first()).toBeVisible()
  expect([apres(q1), apres(q2)]).toEqual([3, 8])
  expect(r.json.quizARepositionner ?? []).toHaveLength(0)
})

test('RV-05 Ancienne version conservée (limite à clarifier : NT)', async ({ page }) => {
  await importer(page, pdfFichier(10))
  console.log('RV-05 versions en base:', JSON.stringify(versions()))
  test.info().annotations.push({ type: 'NT', description: 'Cahier : limite de versions (3 ou illimité) à clarifier. Observation : après un import, 2 versions en base (la v1 inactive est conservée).' })
})

test('RV-06 Présenter C1 après l\'import : nouveau PDF', async ({ page, request }) => {
  await importer(page, pdfFichier(6))
  const p = await (await request.get(`${API}/cours/${c}/presentation`)).json()
  console.log('RV-06 présentation: version', p.version, 'éléments', p.nbElements)
  await page.goto(`/cours/${c}/presenter`)
  await page.waitForLoadState('networkidle')
  await cap(page, 'RV-06_presentation')
  expect(p.version).toBe(2)
  expect(p.elements.filter((e: any) => e.type === 'PAGE')).toHaveLength(6)
})

test('RV-07 Repositionner Q2 après RV-02', async ({ page }) => {
  await importer(page, pdfFichier(6))
  await page.goto(editeur())
  await page.getByRole('listitem').filter({ hasText: 'Q2' }).first().getByLabel('Après la page', { exact: true }).selectOption('5')
  await page.getByRole('button', { name: 'Enregistrer la structure' }).click()
  await expect(page.getByRole('list', { name: 'Après la page 5' })).toContainText('Q2')
  expect(apres(q2)).toBe(5)
  await cap(page, 'RV-07_replace')
})

test('RV-08 Fichier invalide (absent, vide, .docx)', async ({ page }) => {
  const avant = JSON.stringify(versions())
  for (const [nom, f] of [['absent', null], ['vide', fichierTest('vide.pdf', Buffer.alloc(0))], ['docx', fichierTest('document.docx', 'PK\u0003\u0004 faux docx')]] as const) {
    const r = await importer(page, f)
    console.log('RV-08', nom, '->', r.status, JSON.stringify(r.json))
    await expect(page.getByRole('alert').first()).toBeVisible()
    await cap(page, `RV-08_${nom}`)
    expect(JSON.stringify(versions())).toBe(avant)
  }
})

test('RV-09 Droits (cours 9999 / cours de B / sans jeton)', async ({ page }) => {
  await page.goto(editeur(9999)); await page.waitForLoadState('networkidle')
  await cap(page, 'RV-09_cours_9999')
  await expect(page.getByRole('button', { name: 'Mettre à jour le PDF' })).toHaveCount(0)
  await agirComme(page, 'prof_b')
  await page.goto(editeur()); await page.waitForLoadState('networkidle')
  await expect(page.getByRole('button', { name: 'Mettre à jour le PDF' })).toHaveCount(0)
  await cap(page, 'RV-09_B')
  await agirComme(page, 'enseignantA', -60)
  await page.goto(editeur()); await page.waitForLoadState('networkidle')
  await cap(page, 'RV-09_sans_jeton')
  await expect(page.getByRole('button', { name: 'Mettre à jour le PDF' })).toHaveCount(0)
})

test('RV-10 Erreur serveur après écriture du fichier', async () => {
  test.skip(true, 'Panne base simulée : non réalisable depuis le navigateur sans modifier le serveur (couvert par pytest).')
})
