from pathlib import Path
from violence_dataset import ViolenceDataset

root = Path("datasets/RWF-2000")

train = ViolenceDataset(root, "train")
val = ViolenceDataset(root, "val")

print("Training videos:", len(train))
print("Validation videos:", len(val))

video, label = train[0]

print("Video shape:", video.shape)
print("Label:", label.item())
print("Finite values:", video.isfinite().all().item())