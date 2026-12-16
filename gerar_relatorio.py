import os
import re
import json
import warnings
import datetime
import urllib.error
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from weasyprint import HTML

warnings.filterwarnings("ignore")

try:
    from duckduckgo_search import DDGS
    TEM_DDGS = True
except Exception:
    TEM_DDGS = False


def buscar_google_news_rss(consulta, limite=3):
    url = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote(consulta)
        + "&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    resultados = []
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raiz = ET.fromstring(resp.read())
            for item in raiz.findall(".//item")[:limite]:
                titulo = item.findtext("title", "").strip()
                link = item.findtext("link", "").strip()
                data_pub = item.findtext("pubDate", "").strip()
                fonte_el = item.find("source")
                site_fonte = fonte_el.attrib.get("url", "") if fonte_el is not None else ""
                resultados.append(
                    f"- {titulo} ({data_pub}) | Fonte: {site_fonte} | Link: {link}"
                )
    except Exception as e:
        print(f"Aviso RSS ({consulta[:30]}...): {e}")
    return resultados


def buscar_web_ddg(consulta, limite=2):
    if not TEM_DDGS:
        return []
    resultados = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(consulta, region="br-pt", max_results=limite):
                titulo = r.get("title", "")
                href = r.get("href", "")
                resumo = r.get("body", "")[:120]
                resultados.append(f"- {titulo}: {resumo} | Link: {href}")
    except Exception:
        pass
    return resultados


def coletar_pesquisa_semanal():
    consultas = {
        "ALERTAS ANVISA E PARCEIROS": [
            'Anvisa suplemento proibido OR recolhimento Dux OR Equaliv OR "Essential Nutrition" OR "Pura Vida"',
            '(Dux OR Equaliv OR Maurten OR Haoma OR Jungle OR Z2 OR Dobro) lançamento OR Anvisa',
        ],
        "SUPLEMENTOS E PERFORMANCE": [
            'marca brasileira "gel de carboidrato" OR "eletrólitos" natural corrida clean label',
        ],
        "GRAB AND GO E BEBIDAS": [
            'marca brasileira artesanal kombucha OR "bebida funcional" OR shot empório',
        ],
        "SNACKS E DOCES": [
            'marca brasileira "granola artesanal" OR "snack saudável" sem açúcar clean label',
            'marca brasileira chocolate "bean to bar" premiado cacau origem',
        ],
        "MERCEARIA E BODY & HOME": [
            'marca brasileira artesanal "mel nativo" OR pasta castanha empório gourmet',
            'marca brasileira "protetor solar mineral" OR "cosmético natural" esporte vegano',
        ],
        "RADAR INTERNACIONAL": [
            '"electrolyte" OR "protein bar" OR "functional beverage" emerging brand startup USA',
        ],
    }

    blocos = []
    for secao, lista_q in consultas.items():
        itens = []
        for q in lista_q:
            itens.extend(buscar_google_news_rss(q, limite=3))
            itens.extend(buscar_web_ddg(q, limite=2))
        if itens:
            blocos.append(f"### {secao}\n" + "\n".join(itens[:6]))

    texto_pesquisa = "\n\n".join(blocos)
    return texto_pesquisa[:5500]


def extrair_conteudo_resposta(texto_bruto):
    texto_bruto = texto_bruto.strip()
    if not texto_bruto:
        return ""

    if not texto_bruto.startswith("{") and "data:" in texto_bruto:
        pedacos = []
        for linha in texto_bruto.splitlines():
            linha = linha.strip()
            if not linha.startswith("data:"):
                continue
            dado = linha[5:].strip()
            if not dado or dado == "[DONE]":
                continue
            try:
                evento = json.loads(dado)
                escolhas = evento.get("choices") or []
                if escolhas:
                    delta = escolhas[0].get("delta") or {}
                    msg = escolhas[0].get("message") or {}
                    trecho = delta.get("content") or msg.get("content") or ""
                    if trecho:
                        pedacos.append(trecho)
            except json.JSONDecodeError:
                continue
        if pedacos:
            return "".join(pedacos).strip()

    try:
        dados = json.loads(texto_bruto)
        escolhas = dados.get("choices") or []
        if escolhas:
            msg = escolhas[0].get("message") or {}
            return (msg.get("content") or "").strip()
    except json.JSONDecodeError:
        return ""
    return ""


def chamar_github_models(prompt, token):
    tentativas = [
        ("https://models.github.ai/inference/chat/completions", "openai/gpt-4o-mini", True),
        ("https://models.github.ai/inference/chat/completions", "openai/gpt-4o-mini", False),
        ("https://models.inference.ai.azure.com/chat/completions", "gpt-4o-mini", True),
        ("https://models.github.ai/inference/chat/completions", "openai/gpt-4o", True),
    ]

    erros = []
    for url, modelo, usar_stream in tentativas:
        print(f"A consultar {modelo} (stream={usar_stream})...")
        payload = {
            "model": modelo,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 2800,
            "stream": usar_stream,
        }
        corpo = json.dumps(payload).encode("utf-8")
        headers = {
            "Accept": "text/event-stream, application/json" if usar_stream else "application/json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "CacadorMarcasTFC/1.0",
        }

        req = urllib.request.Request(url, data=corpo, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status = getattr(resp, "status", 200)
                blocos = []
                while True:
                    pedaco = resp.read(4096)
                    if not pedaco:
                        break
                    blocos.append(pedaco)
                texto_bruto = b"".join(blocos).decode("utf-8", errors="replace")

            conteudo = extrair_conteudo_resposta(texto_bruto)
            if conteudo:
                print(f"Resposta recebida com sucesso ({len(conteudo)} caracteres).")
                return conteudo

            aviso = f"{modelo} devolveu resposta vazia (HTTP {status}, {len(texto_bruto)} bytes)."
            print("Aviso:", aviso)
            erros.append(aviso)

        except urllib.error.HTTPError as e:
            detalhe = e.read().decode("utf-8", errors="replace")[:300]
            aviso_http = f"HTTP {e.code} em {modelo}: {detalhe}"
            print("Aviso:", aviso_http)
            erros.append(aviso_http)
        except Exception as e:
            aviso_exc = f"Falha em {modelo}: {type(e).__name__}: {e}"
            print("Aviso:", aviso_exc)
            erros.append(aviso_exc)

    raise RuntimeError(
        "Não foi possível obter resposta do GitHub Models. Detalhes: " + " | ".join(erros)
    )


def main():
    fuso_br = datetime.timezone(datetime.timedelta(hours=-3))
    data_hoje = datetime.datetime.now(fuso_br).strftime("%d/%m/%Y")

    arq_historico = "historico_marcas.txt"
    historico = ""
    if os.path.exists(arq_historico):
        with open(arq_historico, "r", encoding="utf-8") as f:
            historico = f.read().strip()

    exclusao_extra = f", {historico}" if historico else ""
    contexto_pesquisa = coletar_pesquisa_semanal()

    prompt = f"""Você é o "Caçador de Marcas Premium" da área de Produtos do TFC Food Market.

CONTEXTO: O TFC Food Market é a loja de alimentação saudável da Track&Field (20 lojas no Brasil), ligada ao esporte. Quem lê este relatório é a Coordenadora de Produtos.
DATA DA SEMANA: {data_hoje}

MISSÃO: Selecione de 5 a 8 MARCAS reais (alimentos, bebidas, nutrição esportiva ou cuidados pessoais naturais) com perfil premium e quase exclusivo para prospectar.
CATEGORIAS DO TFC: Suplementos, Grab and Go, Snacks, Doces, Mercearia e Body & Home.

CRITÉRIOS (atender pelo menos 3): posicionamento premium/clean label; quase exclusiva (fora de grandes redes nacionais de supermercado/farmácia); conexão com esporte/bem-estar; sinais de tração; viável no Brasil.

NÃO SUGERIR ESTAS MARCAS (já trabalhamos ou já sugerimos):
A Confiteria, A Tal da Castanha, Água na Caixa, Alkimia, Alva, Ama, Bellevue, Better PB, Brasil Frutt, Bratatouille, California, Care, Casa Lasevicius, Casa Roncador, Chef di Serio, De Iva, Despertah, Dobro, Doces Vivinha, Dux, Equaliv, Essential Nutrition, Floa, Gorilla, Grandma's, Grano Square, Green People, Groovi, Guppy, Haoma, Hortalícia, Iamaní, Jui, Jungle, Kokua, Lagar H, Le Gastronomia, Legacy, Leitíssimo, Liquidz, Luzz Cacau, Manduí, Marshalls, Matury, Maurten, Minalba, Minamihara, Mitto, Miya, Mushin, Naked Nuts, Natural Brasil, Nude, Ouro Fino, Pincbar, Plant Power, Pomander, Popai, Pura Vida, Push Matcha, Refazenda, Repeat, Rocca, Sabiá, Saboaria, San Pellegrino, Santo Óleo, Sede, Selva e Paz, Shotly, Solo Snacks, Soul Brasil Cuisine, Soulcoco, Suada, Sublyme, Super Coffee, Koala, Caffeine Army, Talchá, Tea+, Terral, Troppo, True Source, Vício Zero, Villa Piva, Vitoria Dworecka, Wewi, Wondr, Yaí, Z2, Zaytas{exclusao_extra}.

FONTES COLETADAS NA WEB HOJE (use apenas links reais presentes abaixo; quando não tiver certeza de preço, registro na ANVISA ou canal, escreva "a verificar"):
{contexto_pesquisa}

FORMATO OBRIGATÓRIO (responda SOMENTE HTML limpo, sem blocos markdown, máximo 15 palavras por célula):
1. <h1>Caçador de Marcas Premium — semana de {data_hoje}</h1>
2. <h2>Resumo da semana</h2> (até 4 linhas)
3. <h2>Alertas de marcas parceiras</h2> (notícias relevantes com data e link, ou "Sem alertas nesta semana")
4. <h2>Marcas por categoria</h2>: subtítulo <h3> por categoria com marca e tabela HTML ordenada pela Nota TFC com as colunas:
   Marca | O que vende | Por que é premium / quase exclusiva | Onde vende e preço | Nota TFC (1 a 5) | Ponto de atenção | Contato | Links (<a href="...">Fonte</a>)
5. <h2>Radar Internacional</h2>: tabela HTML com até 3 marcas internacionais sem distribuição no Brasil (Marca | País | O que vende | Por que importa para o TFC | Links).
6. <h2>Aposta da semana</h2>: lista <ol> com as 2 marcas prioritárias (até 3 linhas cada).
7. <h2>Próximos passos</h2>: até 2 linhas.
8. Última linha: <!-- MARCAS_NOVAS: Marca1, Marca2, Marca3 -->"""

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN não encontrado no ambiente.")

    conteudo_html = chamar_github_models(prompt, token)
    conteudo_html = re.sub(r"^```(?:html)?\s*", "", conteudo_html, flags=re.I)
    conteudo_html = re.sub(r"\s*```$", "", conteudo_html)

    match = re.search(r"<!--\s*MARCAS_NOVAS:\s*(.*?)\s*-->", conteudo_html, flags=re.S | re.I)
    if match and match.group(1).strip():
        novas = match.group(1).strip()
        atualizado = f"{historico}, {novas}" if historico else novas
        with open(arq_historico, "w", encoding="utf-8") as f:
            f.write(atualizado[-5000:])

    html_final = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
  @page {{ size: A4 landscape; margin: 12mm; }}
  body {{ font-family: Arial, Helvetica, sans-serif; font-size: 9.5pt; color: #222; line-height: 1.4; }}
  h1 {{ font-size: 15pt; border-bottom: 2px solid #111; padding-bottom: 5px; }}
  h2 {{ font-size: 12pt; margin-top: 15px; margin-bottom: 5px; }}
  h3 {{ font-size: 10.5pt; margin-top: 10px; margin-bottom: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; font-size: 8.5pt; }}
  th, td {{ border: 1px solid #ccc; padding: 6px; text-align: left; vertical-align: top; }}
  th {{ background-color: #f2f2f2; font-weight: bold; }}
  a {{ color: #0b57d0; text-decoration: none; }}
</style></head><body>{conteudo_html}</body></html>"""

    HTML(string=html_final).write_pdf("relatorio_semanal.pdf")
    print("Ficheiro PDF gerado com sucesso!")


if __name__ == "__main__":
    main()
