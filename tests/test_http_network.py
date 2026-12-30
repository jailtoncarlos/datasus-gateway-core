"""Homologação opt-in do cliente comum contra origens públicas.

Imprime somente endereços públicos, metadados e hashes; os arquivos ficam em
temporários e nenhum conteúdo adquirido entra no repositório.
"""

import hashlib
import ipaddress
import json
import os
import socket
import zipfile
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit

import pytest

from datasus_gateway_core import HttpClient, HttpPolicy, HttpsTransport, SourceIntegrityError, sha256_file

pytestmark = pytest.mark.network
MIB = 1024**2


@pytest.fixture(autouse=True)
def dns_for_homologation(monkeypatch):
    # Somente para diagnóstico quando o resolvedor local não alcança a fonte.
    # O hostname original continua na URL, no SNI e na verificação TLS.
    entries = json.loads(os.environ.get('CORE_HTTP_NETWORK_DNS', '{}'))
    for host, address in entries.items():
        assert host in {'dadosabertos.ans.gov.br', 'tabnet.datasus.gov.br'}
        assert ipaddress.ip_address(address).is_global
    original = socket.getaddrinfo

    def resolve(host, *args, **kwargs):
        return original(entries.get(host, host), *args, **kwargs)

    monkeypatch.setattr(socket, 'getaddrinfo', resolve)


def client(url, **kwargs):
    parsed = urlsplit(url)
    settings = {'connect_timeout': 20, 'read_timeout': 60, 'attempts': 2, **kwargs}
    return HttpClient(
        HttpPolicy((f'{parsed.scheme}://{parsed.netloc}',), allow_http=parsed.scheme == 'http', **settings)
    )


def print_result(label, result):
    print(
        label,
        json.dumps(
            {
                'url': result.url,
                'size': result.size,
                'sha256': result.sha256,
                'etag': result.etag,
                'last_modified': result.last_modified,
                'version_id': result.version_id,
                'verification': result.verification,
                'fetched_at': result.fetched_at.isoformat(),
            },
            ensure_ascii=False,
        ),
    )


def print_response(label, result, *, ephemeral_url=False):
    url = result.url
    if ephemeral_url:
        # O nome do CSV temporário TabNet inclui identificadores da requisição.
        # O relatório público precisa do hash e da proveniência do formulário.
        url = urlsplit(url)._replace(path='/csv/<temporario>.csv', query='').geturl()
    print(
        label,
        json.dumps(
            {
                'url': url,
                'status': result.status,
                'size': len(result.body),
                'sha256': hashlib.sha256(result.body).hexdigest(),
                'content_type': result.headers.get('content-type'),
                'fetched_at': result.fetched_at.isoformat(),
            }
        ),
    )


def _check_vigitel(path):
    with zipfile.ZipFile(path) as archive:
        files = [name for name in archive.namelist() if not name.endswith('/')]
        if len(files) != 1 or not files[0].lower().endswith('.csv') or archive.testzip() is not None:
            raise SourceIntegrityError('Original ZIP/CSV Vigitel inválido.')


def test_vigitel_complete_zip_without_etag(tmp_path):
    url = 'https://svs.aids.gov.br/daent/cgdnt/vigitel/vigitel-2006-2024-peso-rake-csv.zip'
    with client(url, max_redirects=2) as http:
        result = http.download(url, tmp_path / 'vigitel.zip', max_bytes=128 * MIB, validate=_check_vigitel)
    assert result.sha256 == sha256_file(result.path)
    assert 'content' in result.verification
    print_result('Vigitel', result)
    if result.etag is None:
        assert 'strong-etag' not in result.verification


def test_sidra_api_query_and_ceiling():
    url = 'https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos/2024/variaveis/9324'
    params = {'localidades': 'N1[all]'}
    with client(url) as http:
        result = http.get(url, params=params, max_bytes=MIB)
        parsed = json.loads(result.body)
        assert isinstance(parsed, list) and parsed and parsed[0]['id'] == '9324'
        with pytest.raises(SourceIntegrityError):
            http.get(url, params=params, max_bytes=16)
    print_response('SIDRA', result)
    print('SIDRA teto de 16 bytes recusado')


def test_ans_https_original_with_validator(tmp_path):
    url = 'https://dadosabertos.ans.gov.br/FTP/PDA/operadoras_de_plano_de_saude_ativas/Relatorio_cadop.csv'
    with client(url, max_redirects=2) as http:
        result = http.download(url, tmp_path / 'cadop.csv', max_bytes=16 * MIB)
    assert result.sha256 == sha256_file(result.path) and result.size > 0
    print_result('ANS', result)
    assert 'strong-etag' in result.verification


def test_datasus_mirror_generic_and_existing_transport(tmp_path):
    base = 'https://datasus-ftp-mirror.nyc3.digitaloceanspaces.com/SIASUS/200801_/Dados'
    name = 'PAPR0801.dbc'
    url = base + '/' + name
    with client(url) as http:
        result = http.download(url, tmp_path / name, max_bytes=64 * MIB)
    mirror = HttpsTransport(base, timeout=60)
    digest = hashlib.sha256()
    metadata = mirror.metadata(name)
    mirror.download(name, digest.update)
    print_result('Espelho', result)
    assert result.sha256 == digest.hexdigest() == sha256_file(result.path)
    assert result.size == metadata.size and result.etag == metadata.etag
    print('Espelho HttpsTransport: SHA e validadores iguais; origem espelho sem confirmação FTP')


class Form(HTMLParser):
    def __init__(self):
        super().__init__()
        self.selects = {}
        self.action = None
        self.current = None
        self.csv = []
        self.link = None
        self.result_markers = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'form' and values.get('action'):
            self.action = values['action']
        elif tag == 'select':
            name = values.get('name')
            self.current = name if name and not name.startswith('listahidden') else None
            if self.current:
                self.selects[self.current] = []
        elif tag == 'option' and self.current and values.get('value'):
            self.selects[self.current].append(values['value'])
        elif tag == 'a':
            self.link = values.get('href')
            if self.link and urlsplit(self.link).path.lower().endswith('.csv'):
                self.csv.append(self.link)

    def handle_data(self, data):
        normalized = ' '.join(data.lower().split())
        if self.link and 'salva como csv' in normalized:
            self.csv.append(self.link)
        for phrase in ('nenhum dado disponível', 'nenhum arquivo', 'erro', 'não foi possível', 'opções selecionadas'):
            if phrase in normalized:
                self.result_markers.add(phrase)

    def handle_endtag(self, tag):
        if tag == 'select':
            self.current = None
        if tag == 'a':
            self.link = None


def test_tabnet_read_form_post_csv():
    scheme = os.environ.get('CORE_HTTP_TABNET_SCHEME', 'https')
    assert scheme in {'https', 'http'}
    url = f'{scheme}://tabnet.datasus.gov.br/cgi/deftohtm.exe?sia/cnv/qabr.def'
    with client(url, max_redirects=2, connect_timeout=25, read_timeout=90, attempts=3) as http:
        form = http.get(url, max_bytes=4 * MIB)
        parser = Form()
        parser.feed(form.body.decode('latin-1'))
        print_response('TabNet GET', form)
        assert {'Linha', 'Coluna', 'Incremento'} <= parser.selects.keys(), 'Formulário SIA indisponível'
        fields = []
        for name, options in parser.selects.items():
            assert options, f'Campo sem opções: {name}'
            if name == 'Linha':
                value = next(option for option in options if 'Regi' in option and not option.startswith('--'))
            elif name == 'Coluna':
                value = next(option for option in options if option.startswith('--'))
            elif name == 'Arquivos':
                # Uma competência histórica publicada reduz efeitos de
                # atualização enquanto se homologa o transporte.
                value = 'qabr2401.dbf' if 'qabr2401.dbf' in options else options[0]
            elif 'TODAS_AS_CATEGORIAS__' in options:
                value = 'TODAS_AS_CATEGORIAS__'
            else:
                value = options[0]
            fields.append((name, value))
        assert any(name == 'Arquivos' or name.casefold().startswith('pano') for name, _ in fields)
        fields += [('grafico', ''), ('nomedef', urlsplit(url).query), ('formato', 'table'), ('mostre', 'Mostra')]
        action = urljoin(url, parser.action) if parser.action else url.replace('deftohtm.exe', 'tabcgi.exe')
        if urlsplit(action).hostname == 'tabnet.datasus.gov.br' and scheme == 'https':
            action = urlsplit(action)._replace(scheme='https').geturl()
        result = http.request(
            'POST',
            action,
            body=urlencode(fields, encoding='latin-1').encode(),
            headers={'Content-Type': 'application/x-www-form-urlencoded; charset=latin-1', 'Accept-Language': 'pt-BR'},
            read_only=True,
            max_bytes=4 * MIB,
        )
        print_response('TabNet POST', result)
        parser = Form()
        parser.feed(result.body.decode('latin-1'))
        assert parser.csv, f'A consulta não forneceu link CSV; sinais: {sorted(parser.result_markers)}'
        csv_url = urljoin(result.url, parser.csv[0])
        if urlsplit(csv_url).hostname == 'tabnet.datasus.gov.br' and scheme == 'https':
            csv_url = urlsplit(csv_url)._replace(scheme='https').geturl()
        csv = http.get(csv_url, max_bytes=4 * MIB)
        print_response('TabNet CSV', csv, ephemeral_url=True)
        assert b';' in csv.body and len(csv.body) > 10
