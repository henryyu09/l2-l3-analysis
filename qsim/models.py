"""Model training and inference for fill-probability prediction.

Uses scikit-learn classifiers (LogisticRegression, RandomForest).
Each horizon_ns gets its own model.
"""

from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
import joblib
import polars as pl
import numpy as np

class NaiveBaseline:
    """Predicts fill if qty available at touch."""
    def fit(self, X, y):
        self.fill_rate = float(np.mean(y))
    
    def predict_proba(self, X):
        return np.full(len(X), self.fill_rate)
    
    
class LR:
    def __init__(self, C=1.0, max_iter=1000, random_state=42):
        self.scaler = StandardScaler()
        self.model= LogisticRegression(C=C, max_iter=max_iter, random_state=random_state)
        
    def fit(self, X: np.ndarray, y: np.ndarray):
        X_scaled = self.scaler.fit_transform(X)
        self.model.fit(X_scaled, y)
        
    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        X_scaled = self.scaler.transform(X)
        return self.model.predict_proba(X_scaled)[:, 1]
    
class RF:
    def __init__(self, n_estimators=100, min_samples=5, random_state=42):
        self.model = RandomForestClassifier(
            n_estimators=n_estimators,
            min_samples_leaf=min_samples,
            random_state=random_state,
        )
        self.feature_names: list[str] = []
        
    def fit(self, X: np.ndarray, y: np.ndarray, feature_names:list[str] | None = None):
        self.model.fit(X,y)
        if feature_names is not None:
            self.feature_names = feature_names
            
    def feature_importance(self) -> dict[str, float]:
        return dict(zip(self.feature_names, self.model.feature_importances_))
    
    
    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        return self.model.predict_proba(X)[:, 1]

def train_model(
    X_train: "pl.DataFrame",
    y_train: "pl.DataFrame",
    horizon_ns: int,
    model_type: str = "logistic",
) -> object:
    """Train a fill-probability classifier for one time horizon.

    Parameters
    ----------
    X_train : pl.DataFrame
        Training features.
    y_train : pl.DataFrame
        Binary labels for the given horizon.
    horizon_ns : int
        The target horizon in nanoseconds (e.g. 100_000_000).
    model_type : str
        One of ``"logistic"``, ``"random_forest"``.
        Defaults to ``"logistic"``.

    Returns
    -------
    object
        Trained classifier (scikit-learn Estimator).

    Raises
    ------
    NotImplementedError
        When called before implementation is complete.
    """
    y_col = f"filled_{horizon_ns}ns"
    if y_col not in y_train.columns:
        raise ValueError(f"Column {y_col} not in y_train")
    
    y = y_train[y_col].to_numpy()
    X = X_train.to_numpy()
    feature_names = X_train.columns
    
    if model_type == "logistic":
        model = LR()
        model.fit(X, y)
    elif model_type == "random_forest":
        model = RF()
        model.fit(X, y, feature_names=feature_names)
    elif model_type == "naive":
        model = NaiveBaseline()
        model.fit(X, y)
    else:
        raise ValueError(f"Unknown model type: {model_type}")

    joblib.dump(model, f"model/{model_type}_{horizon_ns}ns.joblib")
    return model


def predict_fill_probability(
    model: object,
    X: "pl.DataFrame",
) -> "pl.Series":
    """Predict fill probability for each MBP-10 timestamp.

    Parameters
    ----------
    model : object
        Trained classifier.
    X : pl.DataFrame
        Feature matrix.

    Returns
    -------
    pl.Series
        Predicted probabilities (0–1).

    Raises
    ------
    NotImplementedError
        When called before implementation is complete.
    """
    X_np = X.to_numpy()
    probs = model.predict_proba(X_np)
    return pl.Series("fill_prob", probs)
