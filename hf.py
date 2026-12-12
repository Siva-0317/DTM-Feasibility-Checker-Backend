import socket, requests, os

# Force IPv4 lookups
def getaddrinfo_ipv4(host, port, family=0, type=0, proto=0, flags=0):
    return socket._socket.getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
socket.getaddrinfo = getaddrinfo_ipv4

HF_TOKEN = os.getenv("HF_TOKEN")
headers = {"Authorization": f"Bearer {HF_TOKEN}"}
url = "https://api-inference.huggingface.co/models/meta-llama/Llama-3.2-11B-Instruct"

r = requests.get(url, headers=headers)
print(r.status_code)
