"""Exemplo declarativo totalmente sintético; não é tabela normativa nem dado de pessoa."""

from uuid import UUID

from datasus_gateway_core.contracts import SilverColumnSpec, SilverTableSpec
from datasus_gateway_core.glossary import GlossaryReference, GlossarySpec, GlossaryTermSpec
from datasus_gateway_core.schema import Origin

ORIGIN = Origin(kind='H', reference='Exemplo sintético versionado; não observado ou aprovado como norma.')
SILVER = SilverTableSpec(
    id='synthetic_silver',
    name='Exemplo Silver sintético',
    source='fixture declarativa sintética',
    location='memory://synthetic',
    layout='exemplo de contrato, sem leiaute oficial',
    access='somente demonstração',
    format='tabela lógica',
    periodicity='não aplicável',
    lag='não medido',
    republication='nova versão explícita',
    grain='uma linha fictícia, sem registros materializados',
    candidate_key=('item_code',),
    odcs_id=UUID('00000000-0000-4000-8000-000000000001'),
    odcs_version='1.0.0',
    declare_primary_key=True,
    columns=(
        SilverColumnSpec(
            name='item_code',
            source_name='item_code',
            description='Código fictício, não normativo.',
            data_type='string',
            nullability='required',
            unique=True,
            min_length=0,
            max_length=8,
            role='identificador_tecnico',
            origin=ORIGIN,
        ),
        SilverColumnSpec(
            name='status_code',
            source_name='status_code',
            description='Domínio fictício apenas documental.',
            data_type='string',
            nullability='nullable',
            domain='categorias sintéticas',
            domain_origin='declaração H desta fixture',
            domain_values=('A', 'B'),
            rules=('Regra livre documentada, não executada pelo exportador.',),
            role='atributo',
            origin=ORIGIN,
        ),
        SilverColumnSpec(
            name='example_bucket',
            source_name='example_bucket',
            description='Coluna fictícia de classificação; sem valores.',
            data_type='integer',
            nullability='nullable',
            personal_data='quase_identificador',
            role='atributo',
            origin=ORIGIN,
        ),
    ),
    prohibitions=('Não usar este exemplo como política ou dado aprovado de produção.',),
    limits=('Nenhum registro ou tabela de domínio oficial foi utilizado.',),
)
GLOSSARY = GlossarySpec(
    name='Synthetic',
    version='1.0.0',
    terms=(
        GlossaryTermSpec(
            name='ExampleCode',
            parent='Synthetic.Examples',
            display_name='Código de exemplo',
            description='Termo fictício, com vírgula e "aspas".\nNão é referência normativa.',
            synonyms=('código fictício',),
            origin=ORIGIN,
        ),
        GlossaryTermSpec(
            name='Examples',
            description='Agrupador sintético; nenhuma definição clínica.',
            references=(GlossaryReference(name='fonte sintética', url='https://example.invalid/metadata'),),
            origin=ORIGIN,
        ),
    ),
)
