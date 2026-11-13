import torch
from pathlib import Path
from torch.utils.data import DataLoader
from sklearn.metrics import confusion_matrix, classification_report
from violence_dataset import ViolenceDataset
from violence_model import ViolenceModel

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

dataset = ViolenceDataset(Path("datasets/RWF-2000"), split="val")
loader = DataLoader(dataset, batch_size=2, shuffle=False, num_workers=0)

model = ViolenceModel().to(device)

checkpoint = torch.load(
    "AIengine/violence_model_improved_best.pth",
    map_location=device,
    weights_only=True
)

model.load_state_dict(checkpoint["model_state_dict"])
model.eval()

actuals = []
predictions = []
errors = []

with torch.no_grad():
    for index, (videos, labels) in enumerate(loader):
        videos = videos.to(device)
        outputs = model(videos)
        probabilities = torch.softmax(outputs, dim=1)[:, 1]
        predicted = outputs.argmax(dim=1)

        for i in range(len(labels)):
            actual = labels[i].item()
            prediction = predicted[i].item()
            probability = probabilities[i].item()

            actuals.append(actual)
            predictions.append(prediction)

            if actual != prediction:
                sample_index = index * loader.batch_size + i
                path = dataset.samples[sample_index][0]
                errors.append((path, actual, prediction, probability))

print("Device:", device)
print("\nConfusion Matrix:")
print(confusion_matrix(actuals, predictions))

print("\nClassification Report:")
print(classification_report(
    actuals,
    predictions,
    target_names=["NonFight", "Fight"],
    zero_division=0
))

print(f"\nTotal misclassified videos: {len(errors)}")
print("\nFirst 20 misclassified videos:")

for path, actual, prediction, probability in errors[:20]:
    actual_name = "Fight" if actual == 1 else "NonFight"
    predicted_name = "Fight" if prediction == 1 else "NonFight"

    print(
        f"{path} | Actual: {actual_name} | "
        f"Predicted: {predicted_name} | "
        f"Fight probability: {probability:.4f}"
    )