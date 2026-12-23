# ComicTranslate BR

**V0.1.0 — Fundação e Extração Segura.** Projeto de estudo para tradução local de quadrinhos EN → PT-BR. Esta versão somente inspeciona e extrai CBZ; **não traduz ainda**.

## Requisitos

Python 3.11 ou superior e Pillow. Sem GPU, API, servidor web ou modelos de IA. Publicação atômica de saída em Linux (renameat2, sistema de arquivos compatível) e Windows. Use diretório de trabalho privado, com espaço suficiente e sem escrita concorrente de terceiros.

## Instalação no Ubuntu 24.04

Após clonar o repositório:

```bash
sudo apt install python3-venv
cd /media/pool/comictranslate
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
python -m app --version
python -m pytest -q
```

No Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m app --version
.\.venv\Scripts\python.exe -m pytest -q
```

## Uso

```bash
python -m app inspect "/media/pool/books/arquivo.cbz"
mkdir -p data/working
python -m app extract "/media/pool/books/arquivo.cbz" --output data/working/arquivo
python -m app extract --help
```

Substitua o arquivo pelo caminho real. O destino deve ser novo e seu pai deve existir. `inspect` valida os mesmos dados de `extract` em área temporária que é removida ao terminar (precisa de espaço em disco). Não altera o arquivo original. O comando retorna JSON e status 0 em sucesso, status 2 em erro de entrada/extração. Também existe o comando instalado `comictranslate`.

Saída:

```text
data/working/arquivo/
  pages/
    0001.jpg
    0002.png
  ComicInfo.xml   # somente se presente
  manifest.json
```

O manifesto registra o nome original de cada imagem, índice, dimensão, SHA-256, bytes, duplicidade e metadados. Páginas duplicadas são mantidas e marcadas; o primeiro índice correspondente aparece em `duplicate_of`. Ordenação natural por caminho completo. Arquivos não suportados são verificados por CRC e registrados, mas não extraídos. ComicInfo.xml é preservado como bytes, não interpretado.

## Segurança e limites

| Limite | Padrão |
|---|---:|
| CBZ compactado | 1 GiB |
| Diretório central ZIP | 16 MiB |
| Membros | 5.000 |
| Membro descompactado | 64 MiB |
| Total descompactado | 2 GiB |
| Razão de compressão | 1.000:1 |
| Pixels por imagem | 40 milhões |

Todos ajustáveis por flags explícitas (veja `--help`); reduzir conforme capacidade do servidor. Não usa extractall; nomes de saída são gerados. Rejeita travessia, nomes absolutos, colisões Unicode/Windows, symlinks e entradas especiais, criptografia, arquivos com CRC inválido e imagens corrompidas. Diretório temporário é publicado atomicamente sem substituir o destino. Limites reduzem risco, não substituem isolamento para arquivos hostis. ZIP64, multidisco e ZIP autoextraível não são suportados. Formatos aceitos: JPEG, PNG e WebP estáticos. V0.1.0 não interpreta PDFs, CBR ou arquivos XML, não faz OCR, tradução, exportação de CBZ nem integração com Komga.

## Desenvolvimento

```bash
python -m unittest discover -s tests -v
# ou, com dependências de teste:
python -m pytest -q
```

A CI está preparada para Linux e Windows, Python 3.11 e 3.12. Testes usam imagens geradas em memória, sem dados do acervo. Nenhum quadrinho, diálogo de quadrinho, chave ou arquivo pessoal deve ser versionado. Licença final do projeto a definir pelo proprietário; a ausência de LICENSE não concede licença de redistribuição.

Próximo marco: V0.2.0 — detecção de regiões e OCR, após validação da fundação.
