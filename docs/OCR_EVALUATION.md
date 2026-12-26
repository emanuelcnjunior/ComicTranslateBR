# Avaliação local V0.2.0

Executado em CPU com Tesseract 5.5.0, eng, Python 3.12, Pillow 13, em duas páginas de quadrinho ocidental fornecido privadamente pelo proprietário, 1907x2932. Sem publicar imagens ou textos. As 21 regiões de diálogo/narração anotadas manualmente na POC serviram de referência aproximada.

| Modo | Regiões OCR brutas | Palavras brutas | Regiões com palavra abaixo de 60 | Candidatos balão/caixa | Referências com >=1 palavra de confiança >=60 |
|---|---:|---:|---:|---:|---:|
| 3 (padrão) | 39 | 231 | 31 | 12 / 9 | 19/21 |
| 11 | 103 | 325 | 87 | 11 / 7 | 18/21 |

A última métrica verifica geometricamente se pelo menos um centro de palavra com confiança >=60 cai na área manual aproximada. Não mede completude, exatidão do texto, recall de balões nem precisão de detecção. A mesma região de fundo pode ser candidata mais de uma vez. O modo 3 reduz ruído neste caso, mas pode unir regiões próximas, omitir texto e classificar incorretamente. O modo 11 reconheceu texto em arte e omitiu caixas coloridas; pode recuperar registros que o 3 omite. A revisão visual é obrigatória. Tempos observados do processamento por página (excluindo extração): modo 3 ~1,9–2,3 s; modo 11 ~2,5–2,9 s, no ambiente de teste, não no servidor do proprietário.

## Avaliação de alternativas (documental, não benchmark)

- [PaddleOCR / PP-OCRv5](https://paddlepaddle.github.io/PaddleX/3.2/en/pipeline_usage/tutorials/ocr_pipelines/OCR.html): opções de detecção e reconhecimento de texto em inglês por CPU; candidato a motor alternativo para testar sobre recortes de balões. Dependências e modelos não instalados neste ambiente; sem resultado medido.
- [Comic Translate](https://github.com/ogkalu2/comic-translate) usa detector especializado RT-DETR e PP-OCRv5. [Modelo comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector), model card Apache-2.0, inclui classes bubble/text_bubble/text_free e formatos ONNX/safetensors; candidato ao processamento local, especialmente quadrinhos ocidentais. Pesos não baixados/executados nesta etapa; verificar versões, licenças e desempenho no servidor antes de integração.

Não definir um vencedor por documentação. Próximo gate: detector dedicado, comparar recall/precisão de regiões, CER com transcrição revisada, tempo, RAM e falsos positivos em amostra diversificada. Só depois automatizar limpeza e tradução de material real.

## Testes

51 testes locais passaram (31 de regressão, 20 novos), incluindo reconhecimento real de texto sintético. CI Linux instala Tesseract; em Windows, o teste real é ignorado quando o binário não está disponível. Sem APIs externas.
