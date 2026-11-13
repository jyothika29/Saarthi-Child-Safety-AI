import cv2
import numpy as np
import torch
from pathlib import Path
from torch.utils.data import Dataset
from torchvision import transforms


class ViolenceDataset(Dataset):
    def __init__(self, root_dir, split="train", num_frames=16, image_size=112):
        self.root_dir = Path(root_dir)
        self.num_frames = num_frames
        self.samples = []

        folders = {
            "train": [
                ("train/Train_Fight", 1),
                ("train/Train_NonFight", 0)
            ],
            "val": [
                ("val/Val_Fight", 1),
                ("val/Val_NonFight", 0)
            ]
        }

        if split not in folders:
            raise ValueError("split must be 'train' or 'val'")

        for folder, label in folders[split]:
            for path in sorted((self.root_dir / folder).glob("*.avi")):
                self.samples.append((path, label))

        self.transform = transforms.Compose([
            transforms.ToPILImage(),
            transforms.Resize((image_size, image_size)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225]
            )
        ])

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        path, label = self.samples[index]
        cap = cv2.VideoCapture(str(path))

        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Cannot open video: {path}")

        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if frame_count <= 0:
            cap.release()
            raise RuntimeError(f"No frames found: {path}")

        indices = np.linspace(
            0, frame_count - 1, self.num_frames, dtype=int
        )

        frames = []

        for frame_index in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame_index))
            ret, frame = cap.read()

            if not ret:
                cap.release()
                raise RuntimeError(f"Cannot read frame from: {path}")

            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frames.append(self.transform(frame))

        cap.release()

        return torch.stack(frames), torch.tensor(label, dtype=torch.long)