from fastapi import FastAPI
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    StaleElementReferenceException,
    TimeoutException,
    NoSuchElementException,
)
from bs4 import BeautifulSoup
import time
import urllib.parse

app = FastAPI(title="Scraper Licitações PI")

BASE_URL = "https://transparencia2.pi.gov.br/licitacoes/2025/12/12?page={}"
ROW_SELECTOR = "table tbody tr"


def get_driver():
    options = Options()
    # options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1920,1080")
    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(30)
    driver.implicitly_wait(5)
    return driver


def parse_detalhes_page(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    dados = {}

    # --- 1. Dados da Licitação ---
    dados_licitacao_h3 = soup.find("h3", string=lambda t: t and "dados da licitação" in t.lower())
    if dados_licitacao_h3:
        dados_bloco = dados_licitacao_h3.find_parent("div", class_="Paginas_detalhamento__8nMmD")
        if dados_bloco:
            for p in dados_bloco.find_all("p"):
                partes_texto = p.get_text(strip=False).split(":", 1)
                if len(partes_texto) == 2:
                    chave = partes_texto[0].strip()
                    # O valor está no <span> dentro do <p>
                    valor_span = p.find("span", class_="Paginas_span__2H4FS")
                    valor = valor_span.get_text(strip=True) if valor_span else partes_texto[1].strip()

                    # Limpa o &nbsp; (non-breaking space) que vira \u00a0
                    if '\u00a0' in valor:
                        valor = valor.replace('\u00a0', ' ')

                    dados[chave] = valor

    # --- 2. Publicações ---
    publicacoes = []
    pub_h3 = soup.find("h3", string=lambda t: t and "publicações" in t.lower())
    if pub_h3:
        pub_bloco = pub_h3.find_parent("div", class_="Paginas_detalhamento__8nMmD")
        if pub_bloco:
            tabela_pub = pub_bloco.find("table")
            if tabela_pub and tabela_pub.tbody:
                # Itera sobre as linhas <tr> do <tbody>
                for tr in tabela_pub.tbody.find_all("tr"):
                    cols = [c.get_text(strip=True) for c in tr.find_all("td")]
                    if len(cols) >= 3:
                        publicacoes.append({
                            "meio_publicacao": cols[0],
                            "complemento": cols[1],
                            "data_publicacao": cols[2]
                        })
    dados["publicacoes"] = publicacoes

    # --- 3. Arquivos ---
    arquivos = []
    arq_h3 = soup.find("h3", string=lambda t: t and "arquivos" in t.lower())
    if arq_h3:
        arq_bloco = arq_h3.find_parent("div", class_="Paginas_detalhamento__8nMmD")
        if arq_bloco:
            tabela_arq = arq_bloco.find("table")
            if tabela_arq and tabela_arq.tbody:

                for tr in tabela_arq.tbody.find_all("tr"):
                    cols_td = tr.find_all("td")

                    if len(cols_td) >= 5:
                        nome = cols_td[1].get_text(strip=True)
                        tipo = cols_td[2].get_text(strip=True)
                        link_tag = cols_td[4].find("a")
                        url = link_tag.get("href") if link_tag else None

                        if url:
                            url_absoluta = urllib.parse.urljoin(BASE_URL.format(1), url)
                            arquivos.append({
                                "nome": nome,
                                "url": url_absoluta,
                                "tipo": tipo
                            })
    dados["arquivos"] = arquivos

    return dados


def open_detail_from_row(driver, linha, pagina) -> bool:
    """Tenta abrir a página de detalhe a partir de uma linha da tabela.
    Retorna True se a navegação foi iniciada, False caso contrário."""
    try:
        anchor = None
        href = None
        try:
            anchor = linha.find_element(By.CSS_SELECTOR, "a[href]")
            href = anchor.get_attribute("href")
        except NoSuchElementException:
            anchor = None
            href = None

        if href:
            href = urllib.parse.urljoin(BASE_URL.format(pagina), href)
            print(f"  -> Navegando via href: {href}")
            driver.get(href)
            return True

        if anchor:
            print("  -> Navegando via clique no <a>")
            driver.execute_script("arguments[0].scrollIntoView(true);", anchor)
            time.sleep(0.3)
            try:
                anchor.click()
            except Exception:
                driver.execute_script("arguments[0].dispatchEvent(new MouseEvent('click', {bubbles:true}));", anchor)
            return True

        try:
            print("  -> Navegando via clique na <td> (lupa)")
            lupa = linha.find_element(By.CSS_SELECTOR, "td:first-child div")  # Ajuste seletor se necessário
            driver.execute_script("arguments[0].scrollIntoView(true);", lupa)
            time.sleep(0.3)
            try:
                lupa.click()
            except Exception:
                driver.execute_script("arguments[0].dispatchEvent(new MouseEvent('click', {bubbles:true}));", lupa)
            return True
        except NoSuchElementException:
            print("  -> Não foi possível encontrar link ou botão de clique.")
            return False

    except Exception as e:
        print(f"  -> Exceção ao tentar abrir detalhe: {e}")
        return False


def process_row(driver, linha, pagina, todas_licitacoes, index):
    print(f"  Processando linha {index + 1}...")
    try:
        opened = open_detail_from_row(driver, linha, pagina)
        if not opened:
            print(f"Não foi possível abrir detalhe da linha {index + 1}. Pulando.")
            return


        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "div.Paginas_detalhamento__8nMmD"))
        )
        time.sleep(1)

        detalhes = parse_detalhes_page(driver.page_source)
        todas_licitacoes.append(detalhes)
        print(f"Dados extraídos da linha {index + 1}.")

        driver.back()
        WebDriverWait(driver, 10).until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, ROW_SELECTOR)))
        time.sleep(0.8)  # Pausa para estabilizar a página após voltar

    except TimeoutException:
        print(f"Timeout ao processar licitação {index + 1} - pulando.")
        try:
            driver.get(BASE_URL.format(pagina))  # Tenta recarregar a página da lista
            WebDriverWait(driver, 5).until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, ROW_SELECTOR)))
        except Exception:
            print("Falha ao recarregar a página da lista. Abortando.")
            raise
    except (StaleElementReferenceException, NoSuchElementException) as e:
        print(f"Erro ao processar licitação {index + 1}: {type(e).__name__}")
    except Exception as e:
        print(f"Erro inesperado na licitação {index + 1}: {e}")
        try:
            driver.back()
            WebDriverWait(driver, 5).until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, ROW_SELECTOR)))
        except Exception:
            pass


def scrape_licitacoes_detalhadas(max_por_pagina=5):
    driver = get_driver()
    todas_licitacoes = []
    pagina = 1

    try:
        while True:
            url = BASE_URL.format(pagina)
            print(f"Acessando página {pagina}: {url}")
            try:
                driver.get(url)
            except TimeoutException:
                print("Timeout ao carregar a página — pulando.")
                break

            try:
                WebDriverWait(driver, 15).until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, ROW_SELECTOR)))
            except TimeoutException:
                print("Nenhuma tabela (linhas) encontrada ou fim das páginas.")
                break

            linhas = driver.find_elements(By.CSS_SELECTOR, ROW_SELECTOR)
            if not linhas:
                print("Lista de linhas vazia ou fim das páginas.")
                break

            total_na_pagina = min(len(linhas), max_por_pagina)
            print(f"  Encontradas {len(linhas)} linhas. Processando {total_na_pagina}.")

            for index in range(total_na_pagina):
                # Recarrega a lista de elementos a cada iteração para evitar StaleElementReferenceException
                try:
                    linhas_atualizadas = driver.find_elements(By.CSS_SELECTOR, ROW_SELECTOR)
                    if index >= len(linhas_atualizadas):
                        print(f"Linha {index + 1} não encontrada (lista menor após recarregar). Pulando.")
                        break
                    linha = linhas_atualizadas[index]
                    process_row(driver, linha, pagina, todas_licitacoes, index)
                except (StaleElementReferenceException, NoSuchElementException):
                    print(
                        f"Elemento da linha {index + 1} ficou obsoleto antes do processamento. Recarregando lista.")
                    break

            # Lógica de paginação
            try:
                next_button = driver.find_element(By.CSS_SELECTOR, "button[aria-label='Next']")
                if not next_button.is_enabled() or "disabled" in next_button.get_attribute("class"):
                    print("🏁 Botão 'Next' desabilitado. Fim da paginação.")
                    break

                print("  Clicando em 'Next'...")
                next_button.click()
                pagina += 1
                time.sleep(2)
            except NoSuchElementException:
                print("Botão 'Next' não encontrado. Fim da paginação.")
                break
            except Exception as e:
                print(f"Erro ao tentar paginar: {e}. Parando.")
                break

    except Exception as e:
        print(f"Erro geral no scraper: {e}")
    finally:
        print(f"\nScraping finalizado. Total de {len(todas_licitacoes)} licitações extraídas.")
        driver.quit()

    return todas_licitacoes


@app.get("/licitacoes")
def listar_licitacoes():
    dados = scrape_licitacoes_detalhadas()
    return {"total": len(dados), "licitacoes": dados}