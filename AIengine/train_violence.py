import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from pathlib import Path
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
from violence_dataset import ViolenceDataset
from violence_model import ViolenceModel

ROOT = Path("datasets/RWF-2000")
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
BATCH_SIZE = 2
EPOCHS = 10
LEARNING_RATE = 1e-4
CHECKPOINT_PATH = Path("AIengine/violence_model_improved_best.pth")

train_dataset = ViolenceDataset(ROOT, split="train")
val_dataset = ViolenceDataset(ROOT, split="val")

train_loader = DataLoader(
    train_dataset,
    batch_size=BATCH_SIZE,
    shuffle=True,
    num_workers=0,
    pin_memory=torch.cuda.is_available()
)

val_loader = DataLoader(
    val_dataset,
    batch_size=BATCH_SIZE,
    shuffle=False,
    num_workers=0,
    pin_memory=torch.cuda.is_available()
)

model = ViolenceModel().to(DEVICE)
criterion = nn.CrossEntropyLoss()
optimizer = torch.optim.Adam(
    filter(lambda p: p.requires_grad, model.parameters()),
    lr=LEARNING_RATE
)

best_f1 = 0.0

print("Device:", DEVICE)
print("Training videos:", len(train_dataset))
print("Validation videos:", len(val_dataset))

for epoch in range(EPOCHS):
    model.train()
    train_loss = 0.0

    for videos, labels in train_loader:
        videos = videos.to(DEVICE, non_blocking=True)
        labels = labels.to(DEVICE, non_blocking=True)

        optimizer.zero_grad(set_to_none=True)
        outputs = model(videos)
        loss = criterion(outputs, labels)
        loss.backward()
        optimizer.step()

        train_loss += loss.item()

    model.eval()
    predictions = []
    actuals = []
    val_loss = 0.0

    with torch.no_grad():
        for videos, labels in val_loader:
            videos = videos.to(DEVICE, non_blocking=True)
            labels = labels.to(DEVICE, non_blocking=True)

            outputs = model(videos)
            loss = criterion(outputs, labels)
            val_loss += loss.item()

            predictions.extend(outputs.argmax(dim=1).cpu().tolist())
            actuals.extend(labels.cpu().tolist())

    accuracy = accuracy_score(actuals, predictions)
    precision = precision_score(actuals, predictions, zero_division=0)
    recall = recall_score(actuals, predictions, zero_division=0)
    f1 = f1_score(actuals, predictions, zero_division=0)

    print(f"\nEpoch {epoch + 1}/{EPOCHS}")
    print(f"Train Loss: {train_loss / len(train_loader):.4f}")
    print(f"Val Loss: {val_loss / len(val_loader):.4f}")
    print(f"Accuracy: {accuracy:.4f}")
    print(f"Precision: {precision:.4f}")
    print(f"Recall: {recall:.4f}")
    print(f"F1 Score: {f1:.4f}")

    if f1 > best_f1:
        best_f1 = f1
        torch.save(
            {
                "epoch": epoch + 1,
                "model_state_dict": model.state_dict(),
                "optimizer_state_dict": optimizer.state_dict(),
                "f1": f1
            },
            CHECKPOINT_PATH
        )
        print(f"Best model checkpoint saved: {CHECKPOINT_PATH}")

print("\nTraining complete.")
print(f"Best validation F1: {best_f1:.4f}")