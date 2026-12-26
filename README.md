# ComicTranslate BR

**V0.2.1 — OCR híbrido e avaliação de qualidade.** Projeto de estudo para tradução local de quadrinhos EN → PT-BR. Importa CBZ e gera texto, coordenadas e diagnóstico visual; **não traduz ainda**.

## Requisitos

Python 3.11 ou superior e Pillow. Para OCR, Tesseract 5 com idioma inglês instalado separadamente. Sem GPU, API ou servidor web. Publicação atômica de saída em Linux (renameat2, sistema de arquivos compatível) e Windows. Use diretório de trabalho privado, com espaço suficiente e sem escrita concorrente de terceiros.

## Instalação no Ubuntu 24.04

Após clonar o repositório:

```bash
sudo apt install python3-venv tesseract-ocr tesseract-ocr-eng
cd /media/pool/comictranslate
# Ambiente virtual fora do armazenamento agrupado:
sudo mkdir -p /opt/comictranslate
sudo python3 -m venv /opt/comictranslate/venv
/opt/comictranslate/venv/bin/python -m pip install -e ".[test]"
/opt/comictranslate/venv/bin/python -m app --version
/opt/comictranslate/venv/bin/python -m pytest -q
```

No Windows (PowerShell), instale Tesseract 5 com eng e adicione o executável ao PATH para utilizar OCR:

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

Todos ajustáveis por flags explícitas (veja `--help`); reduzir conforme capacidade do servidor. Não usa extractall; nomes de saída são gerados. Rejeita travessia, nomes absolutos, colisões Unicode/Windows, symlinks e entradas especiais, criptografia, arquivos com CRC inválido e imagens corrompidas. Diretório temporário é publicado atomicamente sem substituir o destino. Limites reduzem risco, não substituem isolamento para arquivos hostis. ZIP64, multidisco e ZIP autoextraível não são suportados. Formatos aceitos: JPEG, PNG e WebP estáticos. V0.2.1 não interpreta PDFs, CBR ou XML, não traduz, não exporta CBZ traduzido e não integra com Komga.

## OCR e diagnóstico

```bash
tesseract --list-langs
cd /media/pool/comictranslate
mkdir -p /opt/comictranslate/diagnostics
/opt/comictranslate/venv/bin/python -m app ocr "/media/pool/books/arquivo.cbz" \
  --pages 2-3 --output /opt/comictranslate/diagnostics/teste-v020
```

Substitua o caminho do arquivo. A contagem é baseada nas páginas do CBZ (1 = primeira imagem, inclusive capa). `--pages` aceita listas, intervalos ou `all`. Use um destino novo a cada execução. OCR local por CPU: o comando valida/expande o CBZ em área temporária, processa apenas as páginas indicadas e remove a extração temporária. Não altera o original. Pasta de saída contém:

- `report.json`: páginas, contagens, tempos e configuração;
- `0002_ocr.json`: regiões, linhas, palavras, bounding boxes e confianças por palavra;
- `0002_diagnostic.png`: cópia da página com caixas numeradas (sem alterar a original).

Verde = todas as palavras da região acima/iguais ao limiar; laranja = ao menos uma palavra abaixo dele. Azul = candidato a balão; roxo = candidato a caixa retangular. Esses rótulos são heurísticos, não uma máscara de segmentação. A confiança não é uma probabilidade calibrada nem uma aprovação; todos passam por revisão. Coordenadas em pixels do original no formato [x1,y1,x2,y2], limites direito/inferior exclusivos. Agrupamento e ordem de leitura aproximados. Resultados parciais/erros de OCR não são silenciosamente tratados como tradução.

`--psm 3` (padrão) apresentou menos ruído nas páginas de teste. `--psm 11` tenta texto esparso e pode recuperar regiões omitidas pelo modo 3, mas reconhece mais detalhes da arte. Use `--psm 11` com destino diferente para comparar. `--low-confidence 60` (padrão) sinaliza baixa confiança sem descartar texto; `--timeout 120` limita segundos por execução; `--language eng` seleciona dados de idioma. Também há modos 6 e 12. Processamento inteiramente local.

Ver [avaliação OCR](docs/OCR_EVALUATION.md) para métricas e limitações. Não publique diagnósticos de quadrinhos privados.

## OCR aprimorado (V0.2.1)

O modo padrão permanece Tesseract PSM 3 para compatibilidade. Recomendamos avaliar o novo modo híbrido, que combina PSM 3, PSM 11 e seis recortes sobrepostos (PSM 3 com contraste), preserva observações do primeiro passe e adiciona apenas linhas geometricamente distintas com evidência textual. Não é correção automática de palavras.

```bash
/opt/comictranslate/venv/bin/python -m app ocr "/media/pool/books/arquivo.cbz" \
  --engine hybrid --pages 2-3 --output /opt/comictranslate/diagnostics/teste-v021
```

Use `--no-tiles` se o custo das passagens extras for alto; `--timeout` é por invocação do Tesseract, não tempo total. O relatório inclui origem dos tokens e contagem de complementos. Os diagnósticos ainda exigem revisão.

Para medir cobertura e CER contra suas próprias anotações:

```bash
/opt/comictranslate/venv/bin/python -m app evaluate /opt/comictranslate/diagnostics/teste-v021 referencia.json
```

Veja [OCR avançado e modelos opcionais](docs/OCR_ADVANCED.md) para o formato da referência, resultados reais e instruções de instalação do RT-DETR e PaddleOCR. As integrações externas estão em fase experimental: lógica e decodificação testadas por fixtures, inferência ainda não validada.

## Desenvolvimento

```bash
python -m unittest discover -s tests -v
# ou, com dependências de teste:
python -m pytest -q
```

A CI está preparada para Linux e Windows, Python 3.11 e 3.12. Testes usam imagens geradas em memória, sem dados do acervo. Nenhum quadrinho, diálogo de quadrinho, chave ou arquivo pessoal deve ser versionado. Licença final do projeto a definir pelo proprietário; a ausência de LICENSE não concede licença de redistribuição.

Próximo marco: validação real dos modelos opcionais e qualidade de OCR em amostra diversificada antes da V0.3.0.
