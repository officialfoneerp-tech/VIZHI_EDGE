import os
import io
from ruamel.yaml import YAML
from cryptography.fernet import Fernet
import logging

logger = logging.getLogger(__name__)

class ConfigWriter:
    def __init__(self, config_path="config.yaml", env_path=".env"):
        self.config_path = config_path
        self.env_path = env_path
        self.yaml = YAML()
        self.yaml.preserve_quotes = True
        self.yaml.indent(mapping=2, sequence=4, offset=2)
        
        # Load or generate encryption key
        self.fernet = self._init_encryption()
        
    def _init_encryption(self):
        # 1. Try production path (outside web root)
        prod_key_path = "/etc/tradingbot/encryption.key"
        # 2. Try local dev path
        dev_key_path = ".encryption.key"
        
        key = None
        if os.path.exists(prod_key_path):
            with open(prod_key_path, 'rb') as f:
                key = f.read().strip()
        elif os.path.exists(dev_key_path):
            with open(dev_key_path, 'rb') as f:
                key = f.read().strip()
        else:
            # Generate one for local dev if missing. It decrypts every stored
            # exchange key, so it must never inherit the umask (0664 on this
            # host); create it 0600 and atomically.
            key = Fernet.generate_key()
            try:
                fd = os.open(dev_key_path,
                             os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    os.write(fd, key)
                finally:
                    os.close(fd)
                try:
                    os.chmod(dev_key_path, 0o600)
                except OSError:
                    pass
                logger.warning(f"Generated new encryption key at {dev_key_path}. NEVER commit this file.")
            except FileExistsError:
                with open(dev_key_path, 'rb') as f:
                    key = f.read().strip()
            except Exception as e:
                logger.error(f"Could not save generated encryption key: {e}")
                
        if key:
            return Fernet(key)
        return None

    def encrypt_secret(self, secret: str) -> str:
        if not self.fernet or not secret:
            return secret
        return self.fernet.encrypt(secret.encode()).decode()

    def decrypt_secret(self, encrypted: str) -> str:
        if not self.fernet or not encrypted:
            return encrypted
        try:
            return self.fernet.decrypt(encrypted.encode()).decode()
        except Exception:
            # A Fernet token that does not decrypt was written with ANOTHER
            # key (the key file is missing or different on this host). Handing
            # the token back made it the API key: every exchange call failed
            # with an auth error and nothing said why. Nothing is returned
            # instead, so the account reads as having no usable key.
            if str(encrypted).startswith('gAAAAA'):
                logger.error('A stored secret could not be decrypted with this host\'s '
                             'encryption key - is .encryption.key (or '
                             '/etc/tradingbot/encryption.key) the one it was saved with?')
                return None
            # Legacy plaintext (never encrypted): returned as it is.
            return encrypted

    def save_env_credentials(self, api_key: str, api_secret: str, exchange="binance"):
        prefix = exchange.upper()
        
        # Encrypt the raw keys
        encrypted_key = self.encrypt_secret(api_key)
        encrypted_secret = self.encrypt_secret(api_secret)
        
        updates = {
            f"{prefix}_API_KEY": encrypted_key,
            f"{prefix}_API_SECRET": encrypted_secret
        }
        
        lines = []
        if os.path.exists(self.env_path):
            with open(self.env_path, 'r') as f:
                lines = f.readlines()
                
        new_lines = []
        updated_keys = set()
        
        for line in lines:
            line_stripped = line.strip()
            if not line_stripped or line_stripped.startswith('#'):
                new_lines.append(line)
                continue
                
            if '=' in line:
                k, v = line.split('=', 1)
                k = k.strip()
                if k in updates:
                    # Update existing key
                    new_lines.append(f'{k}="{updates[k]}"\n')
                    updated_keys.add(k)
                else:
                    new_lines.append(line)
            else:
                new_lines.append(line)
                
        # Add new keys that weren't found
        for k, v in updates.items():
            if k not in updated_keys:
                new_lines.append(f'{k}="{v}"\n')
                
        with open(self.env_path, 'w') as f:
            f.writelines(new_lines)
            
    def load_config(self):
        with open(self.config_path, 'r') as f:
            return self.yaml.load(f)
            
    def save_config(self, new_data: dict):
        """
        Updates the yaml file using ruamel to preserve comments.
        We do a deep update to maintain the structure.
        """
        data = self.load_config()
        
        def deep_update(target, source):
            for k, v in source.items():
                if isinstance(v, dict) and k in target and isinstance(target[k], dict):
                    deep_update(target[k], v)
                else:
                    target[k] = v
                    
        deep_update(data, new_data)
        
        with open(self.config_path, 'w') as f:
            self.yaml.dump(data, f)
