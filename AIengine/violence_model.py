import torch
import torch.nn as nn
from torchvision.models import resnet18, ResNet18_Weights


class ViolenceModel(nn.Module):
    def __init__(self, hidden_size=256, pretrained_backbone=True):
        super().__init__()

        weights = ResNet18_Weights.DEFAULT if pretrained_backbone else None
        backbone = resnet18(weights=weights)
        self.feature_extractor = nn.Sequential(*list(backbone.children())[:-1])

        for param in self.feature_extractor.parameters():
                param.requires_grad = False
        self.lstm = nn.LSTM(
            input_size=512,
            hidden_size=hidden_size,
            batch_first=True
        )
        self.classifier = nn.Sequential(
            nn.Dropout(0.5),
            nn.Linear(hidden_size, 2)
        )

    def forward(self, x):
        batch_size, frames, channels, height, width = x.shape
        x = x.reshape(batch_size * frames, channels, height, width)
        features = self.feature_extractor(x)
        features = features.flatten(1)
        features = features.reshape(batch_size, frames, 512)
        _, (hidden, _) = self.lstm(features)
        return self.classifier(hidden[-1])