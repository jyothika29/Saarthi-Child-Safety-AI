import torch
from violence_model import ViolenceModel

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

model = ViolenceModel().to(device)
model.eval()

sample = torch.randn(1, 16, 3, 112, 112).to(device)

with torch.no_grad():
    output = model(sample)

print("Device:", device)
print("Output shape:", output.shape)
print("Output:", output)
print("Model test:", "PASS" if output.shape == (1, 2) else "FAIL")