# Arquitetura

## V0.1.0

CLI → preflight do ZIP → inventário validado → staging privado → leitura limitada/CRC → validação de imagens → manifesto → publicação atômica.

O acervo original deve ser somente leitura no futuro container. O trabalho utiliza diretórios fora do acervo original. Não há comunicação com Komga ou APIs externas.

## V0.2.0

CBZ → extração validada temporária → seleção de páginas → adaptador OCR (protocolo OCREngine) → agrupamento de linhas → candidatos de fundo uniforme → relatório JSON e cópia diagnóstica. Fallback seguro: região sem candidato permanece não classificada. Nenhuma edição do quadrinho original; etapas futuras devem usar revisão de regiões antes de limpeza e tradução.

## V0.2.1

Adaptador híbrido usa PSM 3 como base, PSM 11 e recortes com contraste como complemento. Deduplicação geométrica e proveniência de cada token. O motor Paddle retorna segmentos de linha, não palavras fabricadas. Detector ONNX opcional retorna candidatos bubble/text_bubble/text_free, com score independente do OCR; recortes complementam a página completa. Requer pesos locais e ORT CPU. O comando evaluate mede cobertura aproximada e CER normalizado com referência privada.

## Roadmap

- V0.2.x: avaliar/integrar detector dedicado e OCR alternativo; comparar motores usando recall e CER.
- V0.3.0: tradução contextual e glossários.
- V0.4.0: máscaras, limpeza simples e inpainting opcional.
- V0.5.0: diagramação.
- V0.6.0: pipeline e exportação CBZ.
- V0.7.0–V1.0.0: interface, editor, lote e integração.

Reutilizar motores após avaliação e licenciamento de código, pesos e fontes. CPU como opção obrigatória. Não presumir hardware dedicado.
