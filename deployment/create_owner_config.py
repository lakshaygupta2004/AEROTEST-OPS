"""Create local ignored owner-login material; never print secret values."""
from pathlib import Path
import secrets

from werkzeug.security import generate_password_hash


def create(output: Path) -> tuple[Path, Path]:
    output.mkdir(parents=True, exist_ok=True)
    environment = output / 'render-secrets.env'
    login = output / 'owner-login.txt'
    if environment.exists() or login.exists():
        raise FileExistsError('Owner configuration already exists; it was not overwritten.')
    password = secrets.token_urlsafe(32)
    environment.write_text(
        'AEROTEST_OWNER_PASSWORD_HASH=' + generate_password_hash(password) + '\n'
        'AEROTEST_SESSION_SECRET=' + secrets.token_hex(32) + '\n', encoding='utf-8',
    )
    login.write_text('Owner password (keep private):\n' + password + '\n', encoding='utf-8')
    environment.chmod(0o600)
    login.chmod(0o600)
    return environment, login


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    environment, login = create(root / 'handover' / 'hosting-private')
    print('Render environment file created at: ' + str(environment))
    print('Private owner-login file created at: ' + str(login))
    print('Enter environment values yourself in the hosting dashboard. Never commit or share these files.')
