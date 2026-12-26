# Changelog

## 0.2.1 — 2026-12-25

- OCR híbrido: PSM 3/11 e recortes locais com contraste, complemento conservador e proveniência.
- Avaliação de cobertura e CER contra referência anotada.
- Adaptadores opcionais experimentais para PaddleOCR e RT-DETR ONNX, sem download automático.
- Diagnóstico com detecções, origem, confiança e limites de recortes.
- 20 novos testes (71 no total); 21/21 áreas de referência com token acima do limiar em amostra privada.

## 0.2.0 — 2026-12-25

- Adaptador local Tesseract e seleção de páginas de CBZ.
- Regiões, linhas, palavras e confiança; agrupamento espacial.
- Candidatos heurísticos a balões e caixas e diagnóstico PNG.
- Relatórios JSON e processamento sem sobrescrever destino.
- Comparação dos modos 3 e 11; 20 novos testes, total 51.

## 0.1.0 — 2026-12-23

- CLI de inspeção e extração de CBZ.
- Extração sem recompactar imagens, ordenação natural e manifesto SHA-256.
- Preservação de ComicInfo.xml, sinalização de páginas duplicadas.
- Limites de tamanho, membros, taxa de compactação e pixels, validação de caminhos e CRC.
- Publicação atômica sem sobrescrita em Linux e Windows compatíveis.
- Testes sintéticos e CI para Linux/Windows.
