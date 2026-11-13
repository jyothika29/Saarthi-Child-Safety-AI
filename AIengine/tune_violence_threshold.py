import torch
import numpy as np
from pathlib import Path
from torch.utils.data import DataLoader
from sklearn.metrics import confusion_matrix, precision_score, recall_score, f1_score
from violence_dataset import ViolenceDataset
from violence_model import ViolenceModel

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
ROOT = Path("datasets/RWF-2000")
CHECKPOINT = "AIengine/violence_model_improved_best.pth"

dataset = ViolenceDataset(ROOT, split="val")
loader = DataLoader(dataset, batch_size=2, shuffle=False, num_workers=0)

model = ViolenceModel().to(DEVICE)
checkpoint = torch.load(CHECKPOINT, map_location=DEVICE, weights_only=True)
model.load_state_dict(checkpoint["model_state_dict"])
model.eval()

actuals = []
probabilities = []

with torch.no_grad():
    for videos, labels in loader:
        videos = videos.to(DEVICE)
        outputs = model(videos)
        probs = torch.softmax(outputs, dim=1)[:, 1]

        actuals.extend(labels.tolist())
        probabilities.extend(probs.cpu().tolist())

actuals = np.array(actuals)
probabilities = np.array(probabilities)

print("\nThreshold | Accuracy | Precision | Recall | F1 | False Positives")

for threshold in np.arange(0.30, 0.81, 0.05):
    predictions = (probabilities >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(
        actuals, predictions, labels=[0, 1]
    ).ravel()

    accuracy = (tp + tn) / len(actuals)
    precision = precision_score(actuals, predictions, zero_division=0)
    recall = recall_score(actuals, predictions, zero_division=0)
    f1 = f1_score(actuals, predictions, zero_division=0)

    print(
        f"{threshold:.2f}      | {accuracy:.3f}    | "
        f"{precision:.3f}    | {recall:.3f} | "
        f"{f1:.3f} | {fp}"
    )