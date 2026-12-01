from cryptography.fernet import Fernet

# Generate key (save this securely)
key = Fernet.generate_key()
with open("secret.key", "wb") as f:
    f.write(key)

fernet = Fernet(key)

with open("test.py", "rb") as f:
    data = f.read()

encrypted = fernet.encrypt(data)

with open("test.py.enc", "wb") as f:
    f.write(encrypted)

print("Encryption done")

