# OCR avançado V0.2.1

## Resultado real (CPU, duas páginas privadas, 21 caixas anotadas)

Python 3.12, Pillow 13, Tesseract 5.5.0. Mesmas duas páginas 1907x2932 e referência aproximada transcrita manualmente na POC. Não distribuir as imagens, transcrições ou referências.

| Modo | Regiões OCR brutas | Palavras | Tokens fora das anotações | Cobertura de referência | CER normalizado |
|---|---:|---:|---:|---:|---:|
| PSM 3 | 39 | 231 | 39 | 19/21 | 154/1015 = 15,17% |
| PSM 11 | 103 | 325 | 137 | 18/21 | 146/1015 = 14,38% |
| Híbrido | 41 | 245 | 39 | 21/21 | 104/1015 = 10,25% |

Híbrido recuperou duas regiões omitidas, com 7 linhas complementares na segunda página. Tempo de processamento por página ~4,6–5,9 s no ambiente de teste, sem extração; PSM 3 ~1,9–2,3 s. Não é benchmark no servidor final. Cobertura = pelo menos um centro de token de confiança >=60 na região de referência, não reconhecimento completo ou recall de balões. CER normaliza caixa, pontuação e espaços, compara texto da anotação com tokens atribuídos geometricamente, ordenação aproximada. Tokens fora das caixas podem ser títulos/créditos legítimos; não representam necessariamente falsos positivos. A amostra é pequena e contém erros do OCR e possíveis imprecisões de anotação.

## Avaliar referências próprias

Arquivo JSON (coordenadas originais, índices CBZ 1-based, texto opcional):

```json
{"pages":[{"index":1,"regions":[{"box":[10,20,300,120],"text":"EXAMPLE TEXT"}]}]}
```

Opcionalmente informe `source_sha256` no nível superior para validar identificação do CBZ. Comando `python -m app evaluate DIRETORIO_DIAGNOSTICO REFERENCIA.json --threshold 60`. CER será nulo se não informar textos; regiões sem OCR contam como caracteres omitidos quando a referência contém texto. Não confundir confiança com acerto.

## Detector dedicado RT-DETR (experimental)

Modelo upstream: https://huggingface.co/ogkalu/comic-text-and-bubble-detector (Apache-2.0 segundo a ficha), arquivo pequeno quantizado detector-v4-s_int8.onnx (~11 MB). O adaptador exige a exportação pós-processada de entradas images RGB float32 640x640 e orig_target_sizes (largura,altura), saídas labels/boxes/scores em pixels originais, conforme contrato documentado em https://huggingface.co/Sundowner123/comic-text-and-bubble-detector (espelho/documentação independente). A assinatura é validada ao carregar; não confundir com o export bruto de logits. **Inferência real não executada** nesta etapa (dependência ausente e download indisponível no ambiente). Instalar e testar separadamente.

```bash
cd /media/pool/comictranslate
/opt/comictranslate/venv/bin/python -m pip install -e ".[test,detector]"
mkdir -p /opt/comictranslate/models
curl --fail --location --output /opt/comictranslate/models/detector-v4-s_int8.onnx \
  https://huggingface.co/ogkalu/comic-text-and-bubble-detector/resolve/main/detector-v4-s_int8.onnx
sha256sum /opt/comictranslate/models/detector-v4-s_int8.onnx
```

Confira a revisão e SHA-256 no repositório de origem antes de carregar. A hash local é registrada no report. Use apenas modelos confiáveis; não há download automático no programa. Exemplo:

```bash
/opt/comictranslate/venv/bin/python -m app ocr "/media/pool/books/arquivo.cbz" \
  --engine hybrid --pages 2-3 \
  --detector-model /opt/comictranslate/models/detector-v4-s_int8.onnx \
  --detector-threshold 0.45 --max-detector-crops 60 \
  --output /opt/comictranslate/diagnostics/teste-detector
```

O detector é CPU-only. Crops são complementares ao OCR de página inteira, não substituem observações existentes. Registra quantidade de recortes e omitidos pelo limite. Sobreposição ciano/amarelo = candidatos do detector, não segmentação garantida.

## PaddleOCR opcional (experimental, CPU)

Documentação oficial: https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html. Modelos locais oficiais: https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det e https://huggingface.co/PaddlePaddle/en_PP-OCRv5_mobile_rec. O adaptador exige os três arquivos inference.json, inference.pdiparams e inference.yml de cada modelo. A configuração desliga classificação de orientação e desentortamento de documentos, que poderiam alterar o sistema de coordenadas.

Para isolar as dependências pesadas, crie um segundo venv em /opt:

```bash
cd /media/pool/comictranslate
python3 -m venv /opt/comictranslate/venv-paddle
/opt/comictranslate/venv-paddle/bin/python -m pip install -e ".[test,paddle]" huggingface_hub
mkdir -p /opt/comictranslate/models
/opt/comictranslate/venv-paddle/bin/hf download PaddlePaddle/PP-OCRv5_mobile_det --local-dir /opt/comictranslate/models/PP-OCRv5_mobile_det
/opt/comictranslate/venv-paddle/bin/hf download PaddlePaddle/en_PP-OCRv5_mobile_rec --local-dir /opt/comictranslate/models/en_PP-OCRv5_mobile_rec
```

Verifique requisitos da versão de PaddlePaddle e licenças; primeiro teste uma única página:

```bash
/opt/comictranslate/venv-paddle/bin/python -m app ocr "/media/pool/books/arquivo.cbz" \
  --engine paddle --pages 2 \
  --paddle-det-model /opt/comictranslate/models/PP-OCRv5_mobile_det \
  --paddle-rec-model /opt/comictranslate/models/en_PP-OCRv5_mobile_rec \
  --output /opt/comictranslate/diagnostics/teste-paddle
```

PaddleOCR devolve texto, polígonos e confiança POR LINHA; JSON marca granularity=line e preserva polígono. Métrica word_count não conta segmentos de linha. Compare CER e cobertura, não contagem bruta entre motores. Inferência real, instalação das dependências e compatibilidade com servidor ainda não validadas. Nenhum arquivo de quadrinho é enviado a serviços externos pelo adaptador.

## Gate de qualidade

71 testes locais (20 novos), incluindo regressão do importador, fusão/deduplicação, proveniência, entradas inválidas, decodificação sintética do detector/PaddleOCR e CER. Modelos reais precisam de confirmação no servidor; comparação com PaddleOCR/RT-DETR é pendente. Não avançar para tradução automatizada com confiança/segmentação não revisadas.
